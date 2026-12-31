package main

import (
	"bytes"
	"encoding/json"
	"log/slog"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"time"
)

// Notice is something worth telling the owner. Every one is kept for apps, which show it by rules of their own; the
// rules and the quiet hours in Settings are for the web app's notifications (notify.go).
type Notice struct {
	ID     int64     `json:"id"` // grows with each
	Kind   string    `json:"kind" one:"needs,ci,system,iphone,merged"`
	What   string    `json:"what" one:"ready,merged,main,green,release,released,nightly,failed,held,app,phone,person,review,ends,trouble,membership,reconciler,github,command,mac,signin"`
	Mood   string    `json:"mood" one:"good,caution,bad"` // how to look: a check, a warning, a cross
	Title  string    `json:"title"`
	Text   string    `json:"text"`
	Link   string    `json:"link"`          // the page it is about
	URL    string    `json:"url,omitempty"` // the same on GitHub
	Go     *Go       `json:"go,omitempty"`  // where it is done, when that is somewhere else
	Repo   string    `json:"repo"`
	Pull   int       `json:"pull,omitempty"`
	Commit string    `json:"commit,omitempty"` // of the pull request: what a merge from here is about
	Run    int64     `json:"run,omitempty"`
	Thing  string    `json:"thing,omitempty"` // what it is about: a later one about the same takes its place
	At     time.Time `json:"at"`

	wakes bool // several in one, and one of them is loud
}

// Go is a button that leads out of the dashboard.
type Go struct {
	Name string `json:"name"`
	URL  string `json:"url"`
}

const noticesKept = 500

func (s *Store) notices() []Notice {
	out := []Notice{}
	data, err := os.ReadFile(filepath.Join(s.dir, "notices.jsonl"))
	if err != nil {
		return out
	}
	for _, line := range bytes.Split(data, []byte("\n")) {
		var n Notice
		if json.Unmarshal(line, &n) == nil && n.ID > 0 {
			out = append(out, n)
		}
	}
	return out
}

// notice keeps one more. It is added to the file and not written with it: while the dashboard is deployed anew
// two of them have the same directory.
func (s *Store) notice(n Notice) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	had := s.notices()
	n.ID = n.At.UnixMilli()
	if len(had) > 0 {
		n.ID = max(n.ID, had[len(had)-1].ID+1)
	}
	line, err := json.Marshal(n)
	if err != nil {
		return err
	}
	if len(had) >= 2*noticesKept {
		var all bytes.Buffer
		for _, h := range had[len(had)-noticesKept:] {
			if one, err := json.Marshal(h); err == nil {
				all.Write(append(one, '\n'))
			}
		}
		all.Write(append(line, '\n'))
		return s.write("notices.jsonl", all.Bytes())
	}
	f, err := os.OpenFile(filepath.Join(s.dir, "notices.jsonl"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	_, err = f.Write(append(line, '\n'))
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	return err
}

// Notices is what there is after the one an app had last, oldest first.
type Notices struct {
	Last    int64    `json:"last"` // what to ask with next time
	Notices []Notice `json:"notices"`
}

func (s *Server) noticeList(_ http.ResponseWriter, r *http.Request) (Notices, error) {
	all, after := s.store.notices(), r.URL.Query().Get("after")
	if len(all) > noticesKept {
		all = all[len(all)-noticesKept:]
	}
	out := Notices{Notices: all}
	if len(all) > 0 {
		out.Last = all[len(all)-1].ID
	}
	if after != "" {
		n, err := strconv.ParseInt(after, 10, 64)
		if err != nil {
			return out, say{400, "`after` is the number of a notice.", 0}
		}
		out.Notices = slices.DeleteFunc(all, func(x Notice) bool { return x.ID <= n })
	}
	return out, nil
}

// tell keeps a notice and says that there is one.
func (n *Notifier) tell(x Notice) {
	x.At = time.Now().UTC()
	if err := n.store.notice(x); err != nil {
		slog.Error("a notice could not be kept", "error", err)
		return
	}
	if n.hub != nil {
		n.hub.tell("notice")
	}
}
