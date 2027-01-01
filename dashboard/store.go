package main

import (
	"compress/gzip"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// Store keeps the dashboard's own state in one directory: settings.json (the passcode's hash, the
// GitHub App, the notification rules), audit.jsonl, and what it has read from GitHub, which is only a
// cache: records/ and cache.json can be deleted at any time and are read again.
//
// Files and not a database: there is one process and one owner, the largest file is a run's record,
// and a backup is a copy of the directory.
type Store struct {
	dir string
	mu  sync.Mutex
}

// Settings is everything the owner chose or that was made at setup. It holds secrets: mode 0600.
type Settings struct {
	Passcode string            `json:"passcode,omitempty"` // pbkdf2$<iterations>$<salt>$<hash>
	Sessions map[string]string `json:"sessions,omitempty"` // browsers from before access.json (access.go): sha256 of the cookie's word → when it ends
	App      *App              `json:"app,omitempty"`
	Notify   Notify            `json:"notify"`
	SetupKey string            `json:"setup_key,omitempty"` // shown in the log until the passcode is set
	RunKey   string            `json:"run_key,omitempty"`   // signs the word a run sends its tests with
	// AutoPatch merges Dependabot's patch bumps by themselves once everything passed.
	AutoPatch bool `json:"auto_patch"`
	// AutoMinor does the same with its minor ones, from 1.0 on.
	AutoMinor bool     `json:"auto_minor"`
	Silent    []string `json:"silent,omitempty"` // the iPhone apps no push comes about
	// Review has a pull request merged only once fresh agents have reviewed it (review.go).
	Review bool `json:"review,omitempty"`
	// Gate is what the reconciler was last told of the App's check (gate.go).
	Gate string `json:"gate,omitempty"`
	// MergeAnyway is nothing until the switch is used, or found on.
	MergeAnyway *Anyway `json:"merge_anyway,omitempty"`
}

// App is the GitHub App the dashboard acts as.
type App struct {
	ID            int64  `json:"id"`
	Slug          string `json:"slug"`
	Owner         string `json:"owner"`
	Key           string `json:"key"`
	WebhookSecret string `json:"webhook_secret"`
}

// Entry is one line of the audit log: what was done, to what, from where, and how it went.
type Entry struct {
	At     time.Time `json:"at"`
	Action string    `json:"action"`
	Target string    `json:"target"`
	From   string    `json:"from,omitempty"`
	By     string    `json:"by,omitempty"` // the app it was done in; nothing for the page
	Error  string    `json:"error,omitempty"`
}

func openStore(dir string) (*Store, error) {
	if err := os.MkdirAll(filepath.Join(dir, "records"), 0o700); err != nil {
		return nil, err
	}
	return &Store{dir: dir}, nil
}

// write replaces a file as a whole, so a reader or a crash never meets half of one.
func (s *Store) write(name string, data []byte) error {
	path := filepath.Join(s.dir, name)
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".new-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err = tmp.Write(data); err == nil {
		err = tmp.Sync()
	}
	if cerr := tmp.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}

func (s *Store) read(name string) ([]byte, error) { return os.ReadFile(filepath.Join(s.dir, name)) }

func (s *Store) load(name string, into any) error {
	data, err := os.ReadFile(filepath.Join(s.dir, name))
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	return json.Unmarshal(data, into)
}

// about is how a file stands; nil where there is none.
func (s *Store) about(name string) (fs.FileInfo, error) { return os.Stat(filepath.Join(s.dir, name)) }

func (s *Store) save(name string, v any) error {
	data, err := json.Marshal(v)
	if err != nil {
		return err
	}
	return s.write(name, data)
}

// Settings returns a copy; change them through Change.
func (s *Store) Settings() (Settings, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.settings()
}

func (s *Store) settings() (Settings, error) {
	v := Settings{Notify: defaultNotify()}
	err := s.load("settings.json", &v)
	if v.Sessions == nil {
		v.Sessions = map[string]string{}
	}
	return v, err
}

// Change applies one change to the settings and keeps it.
func (s *Store) Change(change func(*Settings) error) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	v, err := s.settings()
	if err != nil {
		return err
	}
	if err := change(&v); err != nil {
		return err
	}
	return s.save("settings.json", v)
}

func (s *Store) audit(e Entry) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	line, err := json.Marshal(e)
	if err != nil {
		return err
	}
	f, err := os.OpenFile(filepath.Join(s.dir, "audit.jsonl"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	_, err = f.Write(append(line, '\n'))
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	return err
}

// Audit is the newest entries first.
func (s *Store) Audit(limit int) []Entry {
	data, err := os.ReadFile(filepath.Join(s.dir, "audit.jsonl"))
	if err != nil {
		return []Entry{} // (nobody has done anything yet: a list with nothing in it, not nothing)
	}
	lines := strings.Split(strings.TrimSpace(string(data)), "\n")
	out := []Entry{}
	for i := len(lines) - 1; i >= 0 && len(out) < limit; i-- {
		var e Entry
		if json.Unmarshal([]byte(lines[i]), &e) == nil {
			out = append(out, e)
		}
	}
	return out
}

func recordName(repo string, run int64) string {
	return filepath.Join("records", strings.ReplaceAll(repo, "/", "__"), itoa(run)+".json.gz")
}

func (s *Store) keepRecord(repo string, run int64, data []byte) error {
	var b strings.Builder
	z := gzip.NewWriter(&b)
	if _, err := z.Write(data); err != nil {
		return err
	}
	if err := z.Close(); err != nil {
		return err
	}
	return s.write(recordName(repo, run), []byte(b.String()))
}

// Record is the run record standards left for a run, or nil when there is none.
func (s *Store) Record(repo string, run int64) *Record {
	f, err := os.Open(filepath.Join(s.dir, recordName(repo, run)))
	if err != nil {
		return nil
	}
	defer f.Close()
	z, err := gzip.NewReader(f)
	if err != nil {
		return nil
	}
	var r Record
	if json.NewDecoder(z).Decode(&r) != nil {
		return nil
	}
	return &r
}

// once says whether this is the first time something is said, and remembers it. The file is made or found in
// one step, so of two dashboards on the same directory (the old one and the new, while it is deployed anew)
// only one says it.
func (s *Store) once(key string) bool {
	path := filepath.Join(s.dir, "said", fingerprint(key))
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return true
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return !errors.Is(err, fs.ErrExist) // (better said twice than not at all)
	}
	_ = f.Close()
	return true
}

// forget removes records nobody will look at: older than what GitHub keeps itself. And what was said then.
func (s *Store) forget(before time.Time) {
	old, _ := filepath.Glob(filepath.Join(s.dir, "said", "*"))
	for _, path := range old {
		if info, err := os.Stat(path); err == nil && info.ModTime().Before(before) {
			_ = os.Remove(path)
		}
	}
	_ = filepath.WalkDir(filepath.Join(s.dir, "records"), func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return nil
		}
		if info, err := d.Info(); err == nil && info.ModTime().Before(before) {
			_ = os.Remove(path)
		}
		return nil
	})
}

// works says whether the directory can be written, which is all /health needs of it.
func (s *Store) works() bool {
	return s.write(".health", []byte(time.Now().UTC().Format(time.RFC3339))) == nil
}
