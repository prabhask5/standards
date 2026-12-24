package main

import (
	"context"
	"sync"
	"time"
)

// Queue is what has to be read of GitHub again. A thing waits in it once, however often it is asked for,
// and is never read twice at the same time: what is asked for while it is being read is read once more
// afterwards. It has no end to run into, and several readers take from it, so that an event never waits
// for something slow.
type Queue struct {
	mu    sync.Mutex
	due   []string
	asked map[string]bool // waits in due
	busy  map[string]bool // is being read; true when it was asked for again meanwhile
	ring  chan struct{}
}

func newQueue() *Queue {
	return &Queue{asked: map[string]bool{}, busy: map[string]bool{}, ring: make(chan struct{}, 1)}
}

func (q *Queue) add(what string) {
	q.mu.Lock()
	defer q.mu.Unlock()
	if _, reading := q.busy[what]; reading {
		q.busy[what] = true
		return
	}
	if !q.asked[what] {
		q.asked[what] = true
		q.due = append(q.due, what)
		q.wake()
	}
}

func (q *Queue) wake() {
	select {
	case q.ring <- struct{}{}:
	default:
	}
}

// take gives the next one, and has it marked as being read until done is called.
func (q *Queue) take(ctx context.Context) (string, bool) {
	for {
		q.mu.Lock()
		if len(q.due) > 0 {
			what := q.due[0]
			q.due = q.due[1:]
			delete(q.asked, what)
			q.busy[what] = false
			if len(q.due) > 0 {
				q.wake() // the next reader
			}
			q.mu.Unlock()
			return what, true
		}
		q.mu.Unlock()
		select {
		case <-ctx.Done():
			return "", false
		case <-q.ring:
		}
	}
}

func (q *Queue) done(what string) {
	q.mu.Lock()
	again := q.busy[what]
	delete(q.busy, what)
	q.mu.Unlock()
	if again {
		q.add(what)
	}
}

// waits says whether something is still to be read (for the tests).
func (q *Queue) waits(what string) bool {
	q.mu.Lock()
	defer q.mu.Unlock()
	_, reading := q.busy[what]
	return q.asked[what] || reading
}

// together runs all of them at once and gives the first error there was.
func together(all ...func() error) error {
	var wait sync.WaitGroup
	said := make([]error, len(all))
	for i, f := range all {
		wait.Add(1)
		go func() { defer wait.Done(); said[i] = f() }()
	}
	wait.Wait()
	for _, err := range said {
		if err != nil {
			return err
		}
	}
	return nil
}

// soon asks for something again after each of the times: GitHub needs a moment for what it was just told
// to do, and says nothing when it has done it.
func (w *Watcher) soon(what string, after ...time.Duration) {
	for _, d := range after {
		time.AfterFunc(d, func() { w.poke(what) })
	}
}
