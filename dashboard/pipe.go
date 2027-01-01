package main

import (
	"io"
	"net/http"
	"slices"
	"strconv"
	"sync"
	"time"
)

// A pipe between a session and the owner's Mac (docs/mac.md): a port here is a port there, whatever is spoken over it.
// Neither can be called, so both ask here, with what they have to say and for what the other said. What is in it is
// theirs (`Pipe` in mac/bridge.py, which both use, says what); here are only two heaps of letters, which are gone when
// this program ends. Each answer names the heap, so both sides notice when it is another one. A tunnel has its own, by
// the number of its work (`of`); without one it is the pipe all tunnels of a session had together.

const (
	pipeLetter = 1 << 20
	pipeHeap   = 8 << 20 // that nobody has fetched: whoever writes waits
	pipeStale  = 2 * time.Minute
)

type pipe struct {
	name    string
	heaps   [2][][]byte // to the Mac, to the session
	sizes   [2]int
	first   [2]int // the number of the first letter that lies there
	came    [2]int // of the last one each side sent
	changed chan struct{}
	last    time.Time
}

// Pipes are all of them, by their line, and the work that has one of its own.
type Pipes struct {
	mu  sync.Mutex
	all map[string]*pipe
}

func (ps *Pipes) of(id string) *pipe {
	if ps.all == nil {
		ps.all = map[string]*pipe{}
	}
	for old, p := range ps.all {
		if time.Since(p.last) > pipeStale {
			delete(ps.all, old)
		}
	}
	p := ps.all[id]
	if p == nil {
		p = &pipe{name: random(6), changed: make(chan struct{}), last: time.Now()}
		ps.all[id] = p
	}
	return p
}

// waits says whether something lies there for the Mac.
func (ps *Pipes) waits(id string) bool {
	ps.mu.Lock()
	defer ps.mu.Unlock()
	return ps.all[id] != nil && ps.all[id].sizes[0] > 0
}

// drops lets go of the first letter for one side.
func (p *pipe) drops(side int) {
	p.sizes[side] -= len(p.heaps[side][0])
	p.heaps[side], p.first[side] = p.heaps[side][1:], p.first[side]+1
}

// tunnel says whether a piece of work is one, and goes on. Only the last tunnels of a session have a pipe: nobody needs
// more at once, and each may hold some megabytes here.
func (l *line) tunnel(n int) bool {
	const most = 32
	had := 0
	for _, x := range slices.Backward(l.all) {
		if !x.Pipe || x.came != nil || x.Do != "mac" || len(x.Args) != 2 || x.Args[0] != "show" && x.Args[0] != "open" {
			continue
		}
		if had++; x.N == n || had == most {
			return x.N == n
		}
	}
	return false
}

// linePipe takes a letter to the other side and gives those for this one. The Mac and the session ask the same.
func (s *Server) linePipe(w http.ResponseWriter, r *http.Request) {
	of, _ := strconv.Atoi(r.URL.Query().Get("of"))
	s.lines.mu.Lock()
	id, mine := r.PathValue("id"), -1
	if l := s.lines.get(id); l != nil && l.mine && l.ended.IsZero() {
		switch has := fingerprint(bearer(r)); {
		case same(has, l.key):
			mine = 0
		case same(has, l.secret):
			mine = 1
		}
		if r.URL.Query().Has("of") && !l.tunnel(of) {
			mine = -1
		}
	}
	s.lines.mu.Unlock()
	if mine < 0 {
		plain(w, 404, "there is no such session or tunnel, or not any more")
		return
	}
	if of > 0 {
		id += "/" + strconv.Itoa(of)
	}
	letter, err := io.ReadAll(http.MaxBytesReader(w, r.Body, pipeLetter))
	if err != nil {
		plain(w, 413, "a letter is 1 MB at most")
		return
	}
	secs, _ := strconv.Atoi(r.URL.Query().Get("wait"))
	end := time.NewTimer(min(time.Duration(secs)*time.Second, waitsAtMost))
	defer end.Stop()
	ps := &s.lines.pipes
	ps.mu.Lock()
	p := ps.of(id)
	// A tunnel's letters have numbers. One that comes again, because its answer was lost, is dropped; and what is fetched
	// stays until whoever fetches says that it came.
	number, _ := strconv.Atoi(r.URL.Query().Get("letter"))
	if len(letter) > 0 && number > 0 && number <= p.came[mine] {
		letter = nil
	}
	if len(letter) > 0 {
		to := 1 - mine
		if p.sizes[to] > pipeHeap {
			ps.mu.Unlock()
			plain(w, 429, "the other side has much to read")
			return
		}
		p.heaps[to], p.sizes[to] = append(p.heaps[to], letter), p.sizes[to]+len(letter)
		p.came[mine] = max(number, p.came[mine])
		close(p.changed)
		p.changed = make(chan struct{})
		if to == 0 {
			defer func() { s.mac.mu.Lock(); s.mac.rings(); s.mac.mu.Unlock() }()
		}
	}
	if r.URL.Query().Has("put") { // whoever writes reads by another question alone: two answers can pass each other
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("X-Pipe", p.name)
		ps.mu.Unlock()
		return
	}
	got, err := strconv.Atoi(r.URL.Query().Get("got"))
	keeps := err == nil
	for keeps && r.URL.Query().Get("at") == p.name && p.first[mine] < got && len(p.heaps[mine]) > 0 {
		p.drops(mine)
	}
	for over := false; len(p.heaps[mine]) == 0 && !over; {
		p.last = time.Now()
		changed := p.changed
		ps.mu.Unlock()
		select {
		case <-changed:
		case <-end.C:
			over = true
		case <-r.Context().Done():
			return
		}
		ps.mu.Lock()
	}
	p.last = time.Now()
	out, n, name := [][]byte{}, 0, p.name
	for _, one := range p.heaps[mine] {
		if n >= 4<<20 {
			break
		}
		out, n = append(out, one), n+len(one)
	}
	if keeps {
		name += " " + strconv.Itoa(p.first[mine]+len(out))
	} else {
		for range out {
			p.drops(mine)
		}
	}
	if n > 0 {
		close(p.changed)
		p.changed = make(chan struct{})
	}
	ps.mu.Unlock()
	h := w.Header()
	h.Set("Content-Type", "application/octet-stream")
	h.Set("Content-Length", strconv.Itoa(n))
	h.Set("Cache-Control", "no-store")
	h.Set("X-Pipe", name)
	for _, part := range out {
		_, _ = w.Write(part)
	}
}
