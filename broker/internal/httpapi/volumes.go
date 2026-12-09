package httpapi

import (
	"k8s-internal-platform/broker/internal/platform"
	"net/http"
)

func (r *Router) registerVolumes() {
	r.mux.HandleFunc("GET /api/v1/volumes", r.protect(r.handleListVolumes))
	r.mux.HandleFunc("GET /api/v1/volumes/{id}", r.protect(r.handleGetVolume))
	r.mux.HandleFunc("DELETE /api/v1/volumes/{id}", r.protect(r.handleDeleteVolume))
}

func (r *Router) volumeStore(w http.ResponseWriter, req *http.Request) platform.VolumeLifecycleStore {
	if r.cfg.Volumes == nil {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "volume lifecycle is unavailable"))
	}
	return r.cfg.Volumes
}

func renderVolume(v platform.Volume) map[string]any {
	return map[string]any{"id": v.ID, "version": v.Version, "state": v.State, "size": v.RequestedSize, "mountPath": v.MountPath, "storageClass": v.StorageClass,
		"applicationId": v.AppID, "formerApplicationId": v.FormerAppID, "applicationHistory": v.ApplicationHistory,
		"claimName": v.PVCName, "claimUID": v.PVCUID, "pvName": v.PVName, "pvUID": v.PVUID,
		"createdAt": v.CreatedAt, "observedAt": v.ObservedAt, "deletionMessage": v.DeletionMessage}
}

func (r *Router) handleListVolumes(w http.ResponseWriter, req *http.Request) {
	st := r.volumeStore(w, req)
	if st == nil {
		return
	}
	volumes, err := st.ListVolumes(req.Context())
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	items := make([]map[string]any, 0, len(volumes))
	for _, v := range volumes {
		items = append(items, renderVolume(v))
	}
	writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]any{"items": items})
}

func (r *Router) handleGetVolume(w http.ResponseWriter, req *http.Request) {
	st := r.volumeStore(w, req)
	if st == nil {
		return
	}
	v, err := st.GetVolume(req.Context(), req.PathValue("id"))
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusOK, renderVolume(v))
}

func (r *Router) handleDeleteVolume(w http.ResponseWriter, req *http.Request) {
	st := r.volumeStore(w, req)
	if st == nil {
		return
	}
	var body struct {
		Version      int64  `json:"version"`
		Confirmation string `json:"confirmation"`
	}
	if err := decodeJSON(req, &body); err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	v, err := st.BeginVolumeDeletion(req.Context(), req.PathValue("id"), body.Version, body.Confirmation, actorFrom(req), requestID(req))
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	w.Header().Set("Location", "/api/v1/volumes/"+v.ID)
	status := http.StatusAccepted
	if v.State == "deleted" {
		status = http.StatusOK
	}
	writeJSON(w, r.cfg.Logger, status, renderVolume(v))
}
