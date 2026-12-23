package main

import (
	"fmt"
	"net/http"
	"sync"
	"time"
)

// Hub tells every open page what changed, by name; the page then asks for what it shows of it.
type Hub struct {
	mu   sync.Mutex
	ears map[chan string]bool
}

func newHub() *Hub { return &Hub{ears: map[chan string]bool{}} }

func (h *Hub) tell(what string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for c := range h.ears {
		select {
		case c <- what:
		default: // a page that does not keep up gets the next one
		}
	}
}

func (h *Hub) serve(w http.ResponseWriter, r *http.Request) {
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
	fmt.Fprint(w, "retry: 3000\n\n")
	_ = out.Flush()
	beat := time.NewTicker(25 * time.Second)
	defer beat.Stop()
	for {
		_ = out.SetWriteDeadline(time.Now().Add(20 * time.Second))
		select {
		case <-r.Context().Done():
			return
		case <-beat.C:
			fmt.Fprint(w, ": here\n\n")
		case what := <-c:
			fmt.Fprintf(w, "data: %s\n\n", what)
		}
		if out.Flush() != nil {
			return
		}
	}
}
