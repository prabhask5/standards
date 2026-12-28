package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"slices"
	"sync"
	"time"
)

// Hub tells every open page and every app what changed, by name; they then ask for what they show of it.
type Hub struct {
	beat time.Duration
	join time.Duration // names that come within it are sent together, each once
	mu   sync.Mutex
	ears map[*ear]bool
	over chan struct{} // the program ends
}

// Beat is short enough for whatever stands between: Cloudflare ends a stream that is silent for 100 seconds.
func newHub() *Hub {
	return &Hub{beat: 20 * time.Second, join: 50 * time.Millisecond, ears: map[*ear]bool{}, over: make(chan struct{})}
}

const most = 256 // names that wait for one listener; more than that is `all`

// ear is one listener. What waits for it is guarded by the hub's lock.
type ear struct {
	names []string
	wake  chan struct{} // something waits
	look  chan struct{} // whether it may still listen is to be looked at now
}

// pages is how many are open.
func (h *Hub) pages() int {
	h.mu.Lock()
	defer h.mu.Unlock()
	return len(h.ears)
}

func (h *Hub) tell(names ...string) {
	if len(names) == 0 {
		return
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	for e := range h.ears {
		e.add(names)
		knock(e.wake)
	}
}

func (e *ear) add(names []string) {
	for _, n := range names {
		switch {
		case len(e.names) == 1 && e.names[0] == "all":
			return
		case n == "all" || len(e.names) >= most:
			e.names = []string{"all"}
		case !slices.Contains(e.names, n):
			e.names = append(e.names, n)
		}
	}
}

func knock(c chan struct{}) {
	select {
	case c <- struct{}{}:
	default: // it is known already
	}
}

// check has every listener's right to listen looked at now: somebody signed out, or an app was removed.
func (h *Hub) check() {
	h.mu.Lock()
	defer h.mu.Unlock()
	for e := range h.ears {
		knock(e.look)
	}
}

// close ends every stream, so that the program can stop and they connect to the next one.
func (h *Hub) close() { close(h.over) }

func (h *Hub) take(e *ear) []string {
	h.mu.Lock()
	defer h.mu.Unlock()
	names := e.names
	e.names = nil
	return names
}

// Ready is the first word of a stream.
type Ready struct {
	Version string `json:"version"` // of the program that answers: another one after a deployment
}

// Changed says what to read again.
type Changed struct {
	Names []string `json:"names"`
}

// serve goes on for as long as whoever listens may: an app that is removed hears nothing more.
func (h *Hub) serve(w http.ResponseWriter, r *http.Request, may func() bool) {
	out := http.NewResponseController(w)
	e := &ear{wake: make(chan struct{}, 1), look: make(chan struct{}, 1)}
	h.mu.Lock()
	h.ears[e] = true
	h.mu.Unlock()
	defer func() {
		h.mu.Lock()
		delete(h.ears, e)
		h.mu.Unlock()
	}()
	w.Header().Set("Content-Type", "text/event-stream")
	// no-transform: a proxy that compressed the stream would hold it back until it had enough to compress.
	w.Header().Set("Cache-Control", "no-cache, no-transform")
	w.Header().Set("X-Accel-Buffering", "no")
	say := func(text string) bool {
		_ = out.SetWriteDeadline(time.Now().Add(20 * time.Second))
		_, err := fmt.Fprint(w, text)
		return err == nil && out.Flush() == nil
	}
	event := func(kind string, v any) bool {
		data, err := json.Marshal(v)
		return err == nil && say("event: "+kind+"\ndata: "+string(data)+"\n\n")
	}
	if !may() || !event("ready", Ready{version()}) { // (a page from another version offers to load again)
		return
	}
	beat := time.NewTicker(h.beat)
	defer beat.Stop()
	var due <-chan time.Time
	for {
		select {
		case <-r.Context().Done():
			return
		case <-h.over:
			return
		case <-e.look:
			if !may() {
				return
			}
		case <-beat.C:
			if !may() || !say(": beat\n\n") { // (who hears nothing for longer connects anew)
				return
			}
		case <-e.wake:
			if due == nil {
				due = time.After(h.join)
			}
		case <-due:
			due = nil
			if names := h.take(e); len(names) > 0 && !event("change", Changed{names}) {
				return
			}
		}
	}
}
