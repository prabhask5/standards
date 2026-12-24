package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strings"
	"sync"
	"time"
)

// Notify is where pushes go and which. The three kinds: `needs`, something waits for the owner (a pull
// request ready to merge, a red main, a failed release); `ci`, a run of a pull request failed;
// `system`, standards itself had trouble.
type Notify struct {
	URL    string            `json:"url"`   // the ntfy topic's address
	Token  string            `json:"token"` // never sent to the page
	Rules  map[string]string `json:"rules"` // needs, ci, system → instant, batched, off
	Quiet  bool              `json:"quiet"`
	From   string            `json:"from"` // 22:30
	To     string            `json:"to"`
	Zone   string            `json:"zone"`
	Minute int               `json:"minutes"` // how long a batch collects
}

func defaultNotify() Notify {
	return Notify{Rules: map[string]string{"needs": "instant", "ci": "batched", "system": "batched"}, From: "22:00", To: "08:00", Zone: "UTC", Minute: 15}
}

func (n Notify) check() error {
	if n.URL != "" && !strings.HasPrefix(n.URL, "https://") && !strings.HasPrefix(n.URL, "http://") {
		return errors.New("the address of the ntfy topic starts with https://")
	}
	for kind, rule := range n.Rules {
		if kind != "needs" && kind != "ci" && kind != "system" || rule != "instant" && rule != "batched" && rule != "off" {
			return fmt.Errorf("%s: %s is not a rule", kind, rule)
		}
	}
	if _, err := time.LoadLocation(n.Zone); err != nil {
		return fmt.Errorf("%s is not a time zone", n.Zone)
	}
	for _, t := range []string{n.From, n.To} {
		if _, err := time.Parse("15:04", t); err != nil {
			return fmt.Errorf("%q is not a time of day", t)
		}
	}
	if n.Minute < 1 || n.Minute > 24*60 {
		return errors.New("a batch collects for 1 minute to a day")
	}
	return nil
}

// quietAt says whether the quiet hours hold at a moment. They may pass midnight.
func (n Notify) quietAt(now time.Time) bool {
	if !n.Quiet || n.From == n.To {
		return false
	}
	zone, err := time.LoadLocation(n.Zone)
	if err != nil {
		return false
	}
	at := now.In(zone).Format("15:04")
	if n.From < n.To {
		return at >= n.From && at < n.To
	}
	return at >= n.From || at < n.To
}

type push struct {
	Kind, Title, Text, Link string
}

// Notifier sends, holds back and batches.
type Notifier struct {
	store   *Store
	address string // the dashboard's own, for the links
	client  *http.Client

	mu   sync.Mutex
	held []push
	next time.Time
}

func newNotifier(store *Store, address string) *Notifier {
	n := &Notifier{store: store, address: address, client: &http.Client{Timeout: 15 * time.Second}}
	var w waiting
	if err := store.load("held.json", &w); err != nil {
		slog.Warn("the pushes that waited cannot be read", "error", err)
	}
	n.held, n.next = w.Held, w.Next
	return n
}

func (n *Notifier) ready(p *Pull) {
	n.say("ready "+pullKey(p.Repo, p.Number)+p.Commit, push{"needs", fmt.Sprintf("Ready to merge: %s #%d", short(p.Repo), p.Number), p.Title, fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number)})
}

func (n *Notifier) main(repo, state string, run int64) {
	if state == "failed" {
		n.say("main "+repo+itoa(run), push{"needs", short(repo) + ": main is red", "A run on the default branch failed.", fmt.Sprintf("/runs/%s/%d", repo, run)})
	}
}

func (n *Notifier) run(r Run) {
	link, key := fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), fmt.Sprintf("run %d.%d", r.ID, r.Attempt)
	switch {
	case r.State == "standards":
		n.say(key, push{"system", "standards could not finish a run of " + short(r.Repo), strings.Join(r.Incidents, ", "), link})
	case r.State == "failed" && r.Mode == "release":
		n.say(key, push{"needs", short(r.Repo) + ": a release failed", r.Branch, link})
	case r.State == "failed" && r.Mode == "nightly":
		n.say(key, push{"ci", short(r.Repo) + ": the nightly run failed", fmt.Sprintf("%d failed", r.Failed), link})
	case r.State == "failed" && r.Mode == "pr":
		n.say(key, push{"ci", fmt.Sprintf("%s: %s failed", short(r.Repo), r.Branch), r.Title, link})
	}
}

func short(repo string) string { return repo[strings.LastIndex(repo, "/")+1:] }

func (n *Notifier) say(key string, p push) {
	v, err := n.store.Settings()
	if err != nil || v.Notify.URL == "" {
		return
	}
	n.mu.Lock()
	defer n.mu.Unlock()
	if !n.store.once(key) {
		return
	}
	switch v.Notify.Rules[p.Kind] {
	case "instant":
		if !v.Notify.quietAt(time.Now()) {
			go n.send(v.Notify, p)
			return
		}
	case "batched":
	default:
		return
	}
	if len(n.held) == 0 {
		n.next = time.Now().Add(time.Duration(v.Notify.Minute) * time.Minute)
	}
	n.held = append(n.held, p)
	n.keep()
}

// waiting is what is held back, on the disk too: a restart at night must not lose what was to come in the
// morning.
type waiting struct {
	Held []push    `json:"held"`
	Next time.Time `json:"next"`
}

func (n *Notifier) keep() {
	if err := n.store.save("held.json", waiting{n.held, n.next}); err != nil {
		slog.Error("the pushes that wait could not be kept", "error", err)
	}
}

// flush sends what was held back, as one push, once its time has come and the quiet hours are over.
func (n *Notifier) flush(now time.Time) {
	v, err := n.store.Settings()
	if err != nil || v.Notify.quietAt(now) {
		return
	}
	n.mu.Lock()
	if len(n.held) == 0 || now.Before(n.next) {
		n.mu.Unlock()
		return
	}
	held := n.held
	n.held = nil
	n.keep()
	n.mu.Unlock()
	if key, err := json.Marshal(held); err == nil && !n.store.once("batch "+string(key)) {
		return // another dashboard on the same directory has sent them
	}
	if len(held) == 1 {
		n.send(v.Notify, held[0])
		return
	}
	lines := []string{}
	for _, p := range held {
		lines = append(lines, p.Title)
	}
	n.send(v.Notify, push{held[0].Kind, fmt.Sprintf("%d things from CI", len(held)), strings.Join(lines, "\n"), "/"})
}

func (n *Notifier) send(to Notify, p push) {
	if err := n.publish(to, p); err != nil {
		slog.Warn("a push was not sent", "title", p.Title, "error", err)
	}
}

func (n *Notifier) publish(to Notify, p push) error {
	i := strings.LastIndex(strings.TrimRight(to.URL, "/"), "/")
	if i < len("https://") {
		return errors.New("the address of the ntfy topic has no topic")
	}
	topic := strings.TrimRight(to.URL, "/")[i+1:]
	body, err := json.Marshal(map[string]any{"topic": topic, "title": p.Title, "message": p.Text, "click": n.address + p.Link,
		"priority": map[string]int{"needs": 4, "ci": 3, "system": 3}[p.Kind]})
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, to.URL[:i], bytes.NewReader(body))
	if err != nil {
		return err
	}
	if to.Token != "" {
		req.Header.Set("Authorization", "Bearer "+to.Token)
	}
	res, err := n.client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode >= 300 {
		return fmt.Errorf("ntfy answered %d", res.StatusCode)
	}
	return nil
}
