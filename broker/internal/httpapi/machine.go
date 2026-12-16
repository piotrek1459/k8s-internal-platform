package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"

	"k8s-internal-platform/broker/internal/machine"
	"k8s-internal-platform/broker/internal/platform"
)

// MachineStore never receives the raw credential. These endpoints are separate
// from session-authenticated management so new admin routes remain deny-by-default.
type MachineStore interface {
	ListMachineTokens(context.Context) ([]machine.Token, error)
	CreateMachineToken(context.Context, machine.Create, [32]byte, string, string) (machine.Token, error)
	RevokeMachineToken(context.Context, string, string, string) error
	AuthenticateMachine(context.Context, [32]byte) (machine.Token, error)
	AcceptMachineDeployment(context.Context, machine.Deployment, platform.AcceptRequest) (platform.AcceptResult, error)
}

func (r *Router) registerMachines() {
	r.mux.HandleFunc("GET /api/v1/tokens", r.requireAuth(r.listTokens))
	r.mux.HandleFunc("POST /api/v1/tokens", r.requireAuth(r.createToken))
	r.mux.HandleFunc("DELETE /api/v1/tokens/{id}", r.requireAuth(r.revokeToken))
	r.mux.HandleFunc("GET /api/v1/automation/apps/{id}", r.machineRoute(machine.Read, r.machineStatus))
	r.mux.HandleFunc("GET /api/v1/automation/apps/{id}/operations/{operation}", r.machineRoute(machine.Read, r.machineOperation))
	r.mux.HandleFunc("POST /api/v1/automation/apps/{id}/deployments", r.machineRoute(machine.Deploy, r.machineDeploy))
}

func (r *Router) listTokens(w http.ResponseWriter, req *http.Request) {
	items, err := r.cfg.Machines.ListMachineTokens(req.Context())
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]any{"items": items, "enabled": r.cfg.PrivateNetwork.Profile != "home-http"})
}

// Keep credential endpoints bounded and never echo client-controlled field
// names, malformed values or trailing data in parser errors.
func decodeMachineBody(w http.ResponseWriter, req *http.Request, dest any) error {
	dec := json.NewDecoder(http.MaxBytesReader(w, req.Body, 4096))
	dec.DisallowUnknownFields()
	if dec.Decode(dest) != nil || dec.Decode(new(any)) != io.EOF {
		return platform.Errorf(platform.CodeInvalidInput, "invalid automation request")
	}
	return nil
}

func (r *Router) createToken(w http.ResponseWriter, req *http.Request) {
	if r.cfg.PrivateNetwork.Profile == "home-http" {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeForbidden, "machine credentials require private HTTPS or a tunnel"))
		return
	}
	var c machine.Create
	if err := decodeMachineBody(w, req, &c); err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	value := machine.Generate()
	hash, _ := machine.Hash(value)
	token, err := r.cfg.Machines.CreateMachineToken(req.Context(), c, hash, actorFrom(req), requestID(req))
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusCreated, map[string]any{"token": token, "value": value})
}

func (r *Router) revokeToken(w http.ResponseWriter, req *http.Request) {
	err := r.cfg.Machines.RevokeMachineToken(req.Context(), req.PathValue("id"), actorFrom(req), requestID(req))
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

type machineHandler func(http.ResponseWriter, *http.Request, machine.Token, [32]byte)

func (r *Router) machineRoute(scope string, next machineHandler) http.HandlerFunc {
	return func(w http.ResponseWriter, req *http.Request) {
		fields := req.Header.Values("Authorization")
		scheme, raw, ok := strings.Cut(req.Header.Get("Authorization"), " ")
		hash, valid := machine.Hash(raw)
		if !ok || !valid || !strings.EqualFold(scheme, "Bearer") || len(fields) != 1 || len(req.Header.Values("Cookie")) != 0 || r.cfg.PrivateNetwork.Profile == "home-http" {
			writeError(w, r.cfg.Logger, requestID(req), machine.Unauthorized())
			return
		}
		token, err := r.cfg.Machines.AuthenticateMachine(req.Context(), hash)
		if err != nil {
			writeError(w, r.cfg.Logger, requestID(req), err)
			return
		}
		if token.ApplicationID != req.PathValue("id") || (scope != machine.Read && token.Scope != scope) {
			writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeForbidden, "request is outside the token scope"))
			return
		}
		next(w, req, token, hash)
	}
}

func (r *Router) machineStatus(w http.ResponseWriter, req *http.Request, t machine.Token, _ [32]byte) {
	app, err := r.cfg.Store.GetApplication(req.Context(), t.ApplicationID)
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]any{"applicationId": app.ID, "version": app.Version, "activeOperationId": app.ActiveOperationID})
}

func (r *Router) machineOperation(w http.ResponseWriter, req *http.Request, t machine.Token, _ [32]byte) {
	op, err := r.cfg.Store.GetOperation(req.Context(), req.PathValue("operation"))
	var failure *platform.Error
	if err != nil && (!errors.As(err, &failure) || failure.Code != platform.CodeNotFound) {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	if err != nil || op.AppID != t.ApplicationID {
		// Missing and foreign operations have the same externally visible result.
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeNotFound, "operation not found"))
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]any{"operationId": op.ID, "applicationId": op.AppID, "state": op.State, "stage": op.Stage})
}

func (r *Router) machineDeploy(w http.ResponseWriter, req *http.Request, t machine.Token, hash [32]byte) {
	var body struct {
		Digest  string `json:"digest"`
		Version int64  `json:"version"`
	}
	key := req.Header.Get("Idempotency-Key")
	if len(req.Header.Values("Idempotency-Key")) != 1 || strings.TrimSpace(key) == "" || len(key) > 200 {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeInvalidInput, "one Idempotency-Key of 1–200 bytes is required"))
		return
	}
	if err := decodeMachineBody(w, req, &body); err != nil || body.Version < 1 {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeInvalidInput, "expected a digest and positive application version"))
		return
	}
	app, err := r.cfg.Store.GetApplication(req.Context(), t.ApplicationID)
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	// The store derives the full spec from the last successful revision under
	// the same transaction as authorization. No client-supplied spec is reused.
	raw, _ := json.Marshal(body)
	scopedKey := t.Actor() + ":" + hashBytes([]byte(key))
	intent := requestHash(app.ID, t.Actor()+":deploy", raw)
	update := r.cfg.Factory.NewUpdateRequest(app, platform.RevisionSpec{}, body.Version, scopedKey, intent, t.Actor(), requestID(req))
	result, err := r.cfg.Machines.AcceptMachineDeployment(req.Context(), machine.Deployment{Hash: hash, Digest: body.Digest}, update)
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	if r.cfg.Enqueuer != nil {
		r.cfg.Enqueuer.Wake()
	}
	w.Header().Set("Location", "/api/v1/automation/apps/"+app.ID+"/operations/"+result.OperationID)
	writeJSON(w, r.cfg.Logger, http.StatusAccepted, acceptResult(result))
}
