package main

import (
	"bytes"
	"cmp"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"
)

// The services other than GitHub that have machines for nothing (docs/machines.md, Other services): how each is
// spoken to. What is connected, and what is left of it, is in sources.go; what the machines do, in away.go.
//
// Each was read off its own description of its interface. Neither can be tried by a test, so connecting one tries all
// of this on the real one (sources.go, tries), and it is used only once that went well.

// service is one of them, with the owner's key.
type service interface {
	// free says that the key is good and that nothing can be charged, and what is left where the service counts itself.
	free(ctx context.Context) (hoursLeft, error)
	// start gives a new machine once it runs. It may give one along with an error: that has to be removed.
	start(ctx context.Context, name string, most time.Duration) (string, error)
	// tell runs a short script there and gives what it printed.
	tell(ctx context.Context, id, script string) (string, error)
	// awake says whether it runs. With busy it is told that somebody needs it to.
	awake(ctx context.Context, id string, busy bool) (bool, error)
	sleep(ctx context.Context, id string) error // memory and all
	wake(ctx context.Context, id string) error
	remove(ctx context.Context, id string) error
	// named are the machines whose name begins with this: each name with its id.
	named(ctx context.Context, prefix string) (map[string]string, error)
}

// hoursLeft is what a service said of the month: nothing where it says nothing, and no end where it has no limit.
type hoursLeft struct {
	Known    bool
	Used, Of float64 // Of 0: as many as one likes
}

// offer is what is known of a service before anybody is connected.
type offer struct {
	name, title, size string
	hours             float64 // of one machine a month; 0 where the service says it or has no limit
	most              int     // at once, the sleeping ones too
	at                string
	with              func(at, key string) service
}

// The faster one first: the other slows a machine down that is busy for long.
var offers = []offer{
	{"freestyle", "Freestyle", "4 cores and 8 GB", 50, 3, "https://api.freestyle.sh", func(at, key string) service { return freestyle{letters{at: at, key: key, title: "Freestyle"}} }},
	{"instabox", "InstaBox", "4 cores and 8 GB", 0, 1, "https://api.instabox.sh", func(at, key string) service { return instabox{letters{at: at, key: key, title: "InstaBox"}} }},
}

func offered(name string) *offer {
	if i := slices.IndexFunc(offers, func(o offer) bool { return o.name == name }); i >= 0 {
		return &offers[i]
	}
	return nil
}

// notDone is what a service answered instead.
type notDone struct {
	status     int
	code, text string
	wait       time.Duration // not before
}

func (e *notDone) Error() string {
	return cmp.Or(e.text, e.code, fmt.Sprintf("it answered %d", e.status))
}

func noSuch(err error) bool {
	var e *notDone
	return errors.As(err, &e) && (e.status == 404 || e.status == 410)
}

func waits(err error) time.Duration {
	var e *notDone
	if errors.As(err, &e) {
		return e.wait
	}
	return 0
}

// letters is how all of them are spoken to: JSON, with a key.
type letters struct{ at, key, title string }

var toServices = &http.Client{Timeout: 5 * time.Minute, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func (l letters) send(ctx context.Context, method, path string, head map[string]string, body, into any) error {
	var data io.Reader
	if body != nil {
		text, err := json.Marshal(body)
		if err != nil {
			return err
		}
		data = bytes.NewReader(text)
	}
	r, err := http.NewRequestWithContext(ctx, method, l.at+path, data)
	if err != nil {
		return err
	}
	r.Header.Set("Authorization", "Bearer "+l.key)
	r.Header.Set("User-Agent", "standards-dashboard")
	if body != nil {
		r.Header.Set("Content-Type", "application/json")
	}
	for k, v := range head {
		r.Header.Set(k, v)
	}
	res, err := toServices.Do(r)
	if err != nil {
		var u *url.Error
		if errors.As(err, &u) {
			err = u.Err // (without the address)
		}
		return fmt.Errorf("%s cannot be reached: %w", l.title, err)
	}
	defer res.Body.Close()
	text, err := io.ReadAll(io.LimitReader(res.Body, 4<<20))
	if err != nil {
		return fmt.Errorf("%s did not answer whole: %w", l.title, err)
	}
	if res.StatusCode >= 300 {
		return refusedBy(res, text)
	}
	if into == nil || len(bytes.TrimSpace(text)) == 0 {
		return nil
	}
	if err := json.Unmarshal(text, into); err != nil {
		return fmt.Errorf("%s answered something else than it says it does: %w", l.title, err)
	}
	return nil
}

// refusedBy reads both forms: {"code", "message"}, and the same under "error".
func refusedBy(res *http.Response, text []byte) error {
	type form struct {
		Code, Message     string
		RetryAfterSeconds int
	}
	var said struct {
		form
		Error json.RawMessage
	}
	_ = json.Unmarshal(text, &said)
	it := said.form
	if len(said.Error) > 0 {
		_ = json.Unmarshal(said.Error, &it)
	}
	e := &notDone{status: res.StatusCode, code: it.Code, text: it.Message}
	secs, _ := strconv.Atoi(res.Header.Get("Retry-After"))
	e.wait = time.Duration(max(secs, it.RetryAfterSeconds)) * time.Second
	if res.StatusCode == 401 {
		e.text = "the key is not accepted"
	}
	return e
}

// ---- Freestyle ------------------------------------------------------------------------------------

// freestyle: https://api.freestyle.sh/openapi.json. A machine is Ubuntu 24.04, whose first user is an administrator.
type freestyle struct{ letters }

type freestyleVM struct {
	ID    string `json:"id"`
	Name  string `json:"displayName"`
	State string `json:"state"` // starting, running, pausing, paused, stopped
}

const freestyleIdle = 1800 // seconds without network: only where this program is gone and never says a word again

func (f freestyle) free(ctx context.Context) (hoursLeft, error) {
	return hoursLeft{}, f.send(ctx, "GET", "/v5/vms?limit=1", nil, nil, nil)
}

func (f freestyle) start(ctx context.Context, name string, most time.Duration) (string, error) {
	var vm freestyleVM
	err := f.send(ctx, "POST", "/v5/vms", nil, obj{"displayName": name, "idleTimeoutSeconds": freestyleIdle, "maxRunTotalSeconds": int(most.Seconds()), "automaticRestart": false,
		"firewall": obj{"rules": []obj{{"action": "allow", "source": obj{}, "destination": obj{"public": true}}}}}, &vm)
	if err == nil && vm.ID == "" {
		err = errors.New("Freestyle did not say which machine it is")
	}
	if err != nil {
		return vm.ID, err
	}
	return vm.ID, until(ctx, func() (bool, error) { return f.awake(ctx, vm.ID, false) })
}

func (f freestyle) tell(ctx context.Context, id, script string) (string, error) {
	var got struct {
		Stdout, Stderr string
		StatusCode     *int
	}
	err := f.send(ctx, "POST", "/v5/vms/"+url.PathEscape(id)+"/exec-await", nil, obj{"command": "bash -s", "timeoutMs": 120_000, "stdin": base64.StdEncoding.EncodeToString([]byte(atHome + script))}, &got)
	return printed(got.Stdout, got.Stderr, got.StatusCode, err)
}

func (f freestyle) awake(ctx context.Context, id string, _ bool) (bool, error) {
	var vm freestyleVM
	err := f.send(ctx, "GET", "/v5/vms/"+url.PathEscape(id), nil, nil, &vm)
	return vm.State == "running", err
}

func (f freestyle) sleep(ctx context.Context, id string) error {
	return f.send(ctx, "POST", "/v5/vms/"+url.PathEscape(id)+"/pause", nil, nil, nil)
}

func (f freestyle) wake(ctx context.Context, id string) error {
	if on, err := f.awake(ctx, id, false); on || err != nil {
		return err
	}
	if err := f.send(ctx, "POST", "/v5/vms/"+url.PathEscape(id)+"/start", nil, nil, nil); err != nil {
		return err
	}
	return until(ctx, func() (bool, error) { return f.awake(ctx, id, false) })
}

func (f freestyle) remove(ctx context.Context, id string) error {
	return gone(f.send(ctx, "DELETE", "/v5/vms/"+url.PathEscape(id), nil, nil, nil))
}

func (f freestyle) named(ctx context.Context, prefix string) (map[string]string, error) {
	out := map[string]string{}
	const page = 100
	for from := 0; ; from += page {
		var got struct{ VMs []freestyleVM }
		if err := f.send(ctx, "GET", fmt.Sprintf("/v5/vms?limit=%d&offset=%d", page, from), nil, nil, &got); err != nil {
			return out, err
		}
		for _, vm := range got.VMs {
			if strings.HasPrefix(vm.Name, prefix) {
				out[vm.Name] = vm.ID
			}
		}
		if len(got.VMs) < page {
			return out, nil
		}
	}
}

// ---- InstaBox -------------------------------------------------------------------------------------

// instabox: https://api.instabox.sh/v1/openapi.json. A machine is Debian 13 with the usual languages, Docker and a
// browser. What makes, wakes or removes one is an operation that is asked about until it has ended.
type instabox struct{ letters }

type instaboxVM struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	State string `json:"state"` // creating, starting, running, suspending, suspended, resuming, stopped, …
}

type instaboxWork struct {
	ID, MachineID, State string // queued, running, succeeded, failed
	Error                *struct{ Code, Message string }
}

func once() map[string]string { return map[string]string{"Idempotency-Key": random(18)} }

// free: a card has to be on the account before it gives a machine, so it is asked each time whether the plan is the one
// that is never charged. On any other this service is not used.
func (b instabox) free(ctx context.Context) (hoursLeft, error) {
	var got struct {
		Orgs []struct {
			Tier, Kind string
			Personal   bool
			Limits     struct{ FreeSandboxHours float64 }
			Usage      struct{ FreeSandboxHours float64 }
			Billing    struct{ Subscribed bool }
		}
	}
	if err := b.send(ctx, "GET", "/v1/orgs", nil, nil, &got); err != nil {
		return hoursLeft{}, err
	}
	if len(got.Orgs) == 0 {
		return hoursLeft{}, errors.New("the key belongs to no workspace")
	}
	for _, o := range got.Orgs {
		if o.Tier != "free" || o.Billing.Subscribed {
			return hoursLeft{}, fmt.Errorf("the workspace is on the plan %q, which costs money; only the free one is used", o.Tier)
		}
	}
	return hoursLeft{Known: true, Used: got.Orgs[0].Usage.FreeSandboxHours, Of: got.Orgs[0].Limits.FreeSandboxHours}, nil
}

func (b instabox) start(ctx context.Context, name string, _ time.Duration) (string, error) {
	var w instaboxWork
	// ("secrets" none: what the owner keeps there is no machine's here)
	if err := b.send(ctx, "POST", "/v1/machines", once(), obj{"name": name, "templateId": "agent-browser", "secrets": []string{}, "envSecrets": []string{}, "vault": false}, &w); err != nil {
		return "", err
	}
	return w.MachineID, b.ends(ctx, w)
}

// ends waits for an operation.
func (b instabox) ends(ctx context.Context, w instaboxWork) error {
	return until(ctx, func() (bool, error) {
		switch w.State {
		case "succeeded":
			return true, nil
		case "failed":
			if w.Error != nil {
				return false, &notDone{code: w.Error.Code, text: w.Error.Message}
			}
			return false, errors.New("InstaBox could not do it, and does not say why")
		}
		if w.ID == "" {
			return false, errors.New("InstaBox did not say what it does")
		}
		err := b.send(ctx, "GET", "/v1/operations/"+url.PathEscape(w.ID)+"?wait=20s", nil, nil, &w)
		return false, err
	})
}

func (b instabox) tell(ctx context.Context, id, script string) (string, error) {
	var got struct {
		Stdout, Stderr string
		ExitCode       *int
	}
	err := b.send(ctx, "POST", "/v1/machines/"+url.PathEscape(id)+"/exec", nil, obj{"cmd": "bash -s", "timeoutSeconds": 120, "stdin": atHome + script}, &got)
	return printed(got.Stdout, got.Stderr, got.ExitCode, err)
}

// awake also says that what runs there is work: it pauses a machine by itself that looks idle to it, and a command
// that waits for something does.
func (b instabox) awake(ctx context.Context, id string, busy bool) (bool, error) {
	var vm instaboxVM
	err := b.send(ctx, "GET", "/v1/machines/"+url.PathEscape(id), nil, nil, &vm)
	on := vm.State == "running"
	if err == nil && on && busy {
		_ = b.send(ctx, "PUT", "/v1/machines/"+url.PathEscape(id)+"/activity-leases/standards", nil, obj{"ttlSeconds": 600}, nil)
	}
	return on, err
}

func (b instabox) sleep(ctx context.Context, id string) error {
	_ = b.send(ctx, "DELETE", "/v1/machines/"+url.PathEscape(id)+"/activity-leases/standards", nil, nil, nil)
	return b.does(ctx, "POST", id, "/suspend", once())
}

func (b instabox) does(ctx context.Context, method, id, what string, head map[string]string) error {
	var w instaboxWork
	if err := b.send(ctx, method, "/v1/machines/"+url.PathEscape(id)+what, head, nil, &w); err != nil {
		return err
	}
	return b.ends(ctx, w)
}

func (b instabox) wake(ctx context.Context, id string) error {
	if on, err := b.awake(ctx, id, false); on || err != nil {
		return err
	}
	return b.does(ctx, "POST", id, "/resume", once())
}

func (b instabox) remove(ctx context.Context, id string) error {
	head := once()
	head["X-Confirm-Delete"] = id
	var w instaboxWork
	err := b.send(ctx, "DELETE", "/v1/machines/"+url.PathEscape(id), head, nil, &w)
	if err == nil && w.ID != "" { // (or it is gone at once)
		err = b.ends(ctx, w)
	}
	return gone(err)
}

func (b instabox) named(ctx context.Context, prefix string) (map[string]string, error) {
	out := map[string]string{}
	for next := ""; ; {
		var got struct {
			Machines   []instaboxVM
			NextCursor *string
		}
		path := "/v1/machines?limit=100"
		if next != "" {
			path += "&cursor=" + url.QueryEscape(next)
		}
		if err := b.send(ctx, "GET", path, nil, nil, &got); err != nil {
			return out, err
		}
		for _, vm := range got.Machines {
			if strings.HasPrefix(vm.Name, prefix) && vm.State != "deleted" && vm.State != "deleting" {
				out[vm.Name] = vm.ID
			}
		}
		if got.NextCursor == nil || *got.NextCursor == "" || *got.NextCursor == next {
			return out, nil
		}
		next = *got.NextCursor
	}
}

// ---- What they share ------------------------------------------------------------------------------

// atHome comes before every script: what runs one may set little of what a sign-in does.
const atHome = `export HOME="${HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)}" PATH="$PATH:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$HOME"
`

func gone(err error) error {
	if noSuch(err) {
		return nil
	}
	return err
}

func printed(out, bad string, code *int, err error) (string, error) {
	switch {
	case err != nil:
		return out, err
	case code == nil:
		return out, errors.New("the machine did not finish in time")
	case *code != 0:
		return out, errors.New(cmp.Or(lastLine(bad), lastLine(out), fmt.Sprintf("it ended with %d", *code)))
	}
	return out, nil
}

func lastLine(text string) string {
	text = strings.TrimSpace(text)
	return text[strings.LastIndex(text, "\n")+1:]
}

// lookEvery is how often one that starts is looked at.
var lookEvery = 2 * time.Second

func until(ctx context.Context, is func() (bool, error)) error {
	for {
		if yes, err := is(); yes || err != nil {
			return err
		}
		select {
		case <-ctx.Done():
			return errors.New("it took too long")
		case <-time.After(lookEvery):
		}
	}
}

func sourceNames() (out []string) {
	for _, o := range offers {
		out = append(out, o.name)
	}
	return out
}
