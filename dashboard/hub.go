package main

import (
	"fmt"
	"net/http"
	"sync"
	"time"
)

// Hub tells every open page what changed, by name; the page then asks for what it shows of it.
type Hub struct {
	beat time.Duration
	mu   sync.Mutex
	ears map[chan string]bool
}

func newHub() *Hub { return &Hub{beat: 15 * time.Second, ears: map[chan string]bool{}} }

// pages is how many are open.
func (h *Hub) pages() int {
	h.mu.Lock()
	defer h.mu.Unlock()
	return len(h.ears)
}

func (h *Hub) tell(what string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for c := range h.ears {
		select {
		case c <- what:
		default: // a page that does not keep up reads all of it once
			for len(c) > 0 {
				<-c
			}
			c <- "all"
		}
	}
}

// serve goes on for as long as whoever listens may: an app that is removed hears nothing more.
func (h *Hub) serve(w http.ResponseWriter, r *http.Request, may func() bool) {
	out := http.NewResponseController(w)
	c := make(chan string, 64)
	h.mu.Lock()
	h.ears[c] = true
	h.mu.Unlock()
	defer func() {
		h.mu.Lock()
		delete(h.ears, c)
		h.mu.Unlock()
	}()
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Accel-Buffering", "no")
	fmt.Fprintf(w, "retry: 3000\ndata: build:%s\n\n", build()) // (a page from before this one offers to load again)
	_ = out.Flush()
	beat := time.NewTicker(h.beat)
	defer beat.Stop()
	for {
		_ = out.SetWriteDeadline(time.Now().Add(20 * time.Second))
		select {
		case <-r.Context().Done():
			return
		case <-beat.C:
			if !may() {
				return
			}
			fmt.Fprint(w, "data: here\n\n") // (a page that hears nothing for longer connects anew)
		case what := <-c:
			fmt.Fprintf(w, "data: %s\n\n", what)
		}
		if out.Flush() != nil {
			return
		}
	}
}
