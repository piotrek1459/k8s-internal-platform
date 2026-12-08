// A bounded reference HTTP application for data-preservation acceptance.
package main

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"syscall"
	"time"

	_ "modernc.org/sqlite"
)

var buildVersion = "dev"
var filename = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$`)

type app struct {
	db        *sql.DB
	directory string
}
type record struct {
	ID   int64  `json:"id"`
	Text string `json:"text"`
}
type upload struct {
	Name   string `json:"name"`
	SHA256 string `json:"sha256"`
}

func openApp(dir string) (*app, error) {
	if err := os.MkdirAll(filepath.Join(dir, "uploads"), 0700); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", filepath.Join(dir, "notes.db"))
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	if _, err = db.Exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY, text TEXT NOT NULL)`); err != nil {
		db.Close()
		return nil, err
	}
	return &app{db: db, directory: dir}, nil
}

func reply(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func (a *app) handler() http.Handler {
	m := http.NewServeMux()
	m.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		if os.Getenv("UNHEALTHY") == "true" {
			http.Error(w, "deliberately unready", 503)
			return
		}
		if a.db.PingContext(r.Context()) != nil {
			http.Error(w, "database unavailable", 503)
			return
		}
		reply(w, 200, map[string]string{"version": buildVersion})
	})
	m.HandleFunc("GET /state", a.state)
	m.HandleFunc("POST /records", func(w http.ResponseWriter, r *http.Request) {
		r.Body = http.MaxBytesReader(w, r.Body, 8192)
		var body struct {
			Text string `json:"text"`
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || len(body.Text) == 0 || len(body.Text) > 4096 {
			http.Error(w, "invalid record", 400)
			return
		}
		res, err := a.db.ExecContext(r.Context(), `INSERT INTO records(text) VALUES (?)`, body.Text)
		if err != nil {
			http.Error(w, "write failed", 500)
			return
		}
		id, _ := res.LastInsertId()
		reply(w, 201, record{ID: id, Text: body.Text})
	})
	m.HandleFunc("PUT /files/{name}", func(w http.ResponseWriter, r *http.Request) {
		name := r.PathValue("name")
		if !filename.MatchString(name) {
			http.Error(w, "invalid filename", 400)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
		f, err := os.CreateTemp(filepath.Join(a.directory, "uploads"), ".incoming-")
		if err != nil {
			http.Error(w, "upload failed", 500)
			return
		}
		defer os.Remove(f.Name())
		_, err = io.Copy(f, r.Body)
		if err == nil {
			err = f.Sync()
		}
		closeErr := f.Close()
		if err != nil || closeErr != nil {
			http.Error(w, "upload too large or incomplete", 400)
			return
		}
		if err = os.Rename(f.Name(), filepath.Join(a.directory, "uploads", name)); err != nil {
			http.Error(w, "upload failed", 500)
			return
		}
		w.WriteHeader(201)
	})
	m.HandleFunc("GET /files/{name}", func(w http.ResponseWriter, r *http.Request) {
		name := r.PathValue("name")
		if !filename.MatchString(name) {
			http.Error(w, "invalid filename", 400)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		http.ServeFile(w, r, filepath.Join(a.directory, "uploads", name))
	})
	m.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprint(w, page)
	})
	return m
}

func (a *app) state(w http.ResponseWriter, r *http.Request) {
	rows, err := a.db.QueryContext(r.Context(), `SELECT id,text FROM records ORDER BY id`)
	if err != nil {
		http.Error(w, "read failed", 500)
		return
	}
	records := []record{}
	for rows.Next() {
		var v record
		if rows.Scan(&v.ID, &v.Text) != nil {
			rows.Close()
			http.Error(w, "read failed", 500)
			return
		}
		records = append(records, v)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		http.Error(w, "read failed", 500)
		return
	}
	var integrity string
	if a.db.QueryRowContext(r.Context(), `PRAGMA integrity_check`).Scan(&integrity) != nil {
		http.Error(w, "integrity failed", 500)
		return
	}
	files := []upload{}
	entries, err := os.ReadDir(filepath.Join(a.directory, "uploads"))
	if err != nil {
		http.Error(w, "read failed", 500)
		return
	}
	for _, entry := range entries {
		if !filename.MatchString(entry.Name()) {
			continue
		}
		data, err := os.ReadFile(filepath.Join(a.directory, "uploads", entry.Name()))
		if err != nil {
			http.Error(w, "read failed", 500)
			return
		}
		hash := sha256.Sum256(data)
		files = append(files, upload{Name: entry.Name(), SHA256: hex.EncodeToString(hash[:])})
	}
	reply(w, 200, map[string]any{"version": buildVersion, "integrity": integrity, "records": records, "files": files})
}

// Serve returns only after active handlers drain, so the caller can then close
// SQLite. Listen/Serve returns as soon as shutdown closes the listener, which
// alone would permit main to exit before its shutdown goroutine finishes.
func serve(ctx context.Context, s *http.Server, listener net.Listener) error {
	result := make(chan error, 1)
	go func() { result <- s.Serve(listener) }()
	select {
	case err := <-result:
		if !errors.Is(err, http.ErrServerClosed) {
			return err
		}
		return nil
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		if err := s.Shutdown(shutdown); err != nil {
			_ = s.Close()
			return err
		}
		if err := <-result; !errors.Is(err, http.ErrServerClosed) {
			return err
		}
		return nil
	}
}

func run(ctx context.Context, dir string) error {
	a, err := openApp(dir)
	if err != nil {
		return err
	}
	defer a.db.Close()
	listener, err := net.Listen("tcp", ":8080")
	if err != nil {
		return err
	}
	s := &http.Server{Handler: a.handler(), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 15 * time.Second}
	return serve(ctx, s, listener)
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	dir := os.Getenv("DATA_DIR")
	if dir == "" {
		dir = "/data"
	}
	if err := run(ctx, dir); err != nil {
		log.Fatal(err)
	}
}

const page = `<!doctype html><html lang="en"><meta charset="utf-8"><title>Persistence demo</title>
<h1>Persistence demo</h1><p>SQLite records and uploaded files are stored in /data.</p>
<form id="notes"><label>Note <input id="note" maxlength="4096" required></label><button>Save note</button></form>
<form id="uploads"><label>Upload <input id="file" type="file" required></label><button>Upload file</button></form>
<p role="status" id="status"></p><ul id="files"></ul><pre id="state"></pre><script>
async function refresh(){const state=await (await fetch('/state')).json();document.getElementById('state').textContent=JSON.stringify(state,null,2);const list=document.getElementById('files');list.replaceChildren();for(const f of state.files){const item=document.createElement('li');const a=document.createElement('a');a.textContent=f.name;a.href='/files/'+encodeURIComponent(f.name);a.download=f.name;item.append(a);list.append(item)}}
document.getElementById('notes').onsubmit=async e=>{e.preventDefault();const r=await fetch('/records',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:document.getElementById('note').value})});document.getElementById('status').textContent=r.ok?'Note saved':'Save failed';await refresh()};
document.getElementById('uploads').onsubmit=async e=>{e.preventDefault();const f=document.getElementById('file').files[0];const r=await fetch('/files/'+encodeURIComponent(f.name),{method:'PUT',body:f});document.getElementById('status').textContent=r.ok?'File uploaded':'Upload failed';await refresh()};refresh();
</script></html>`
