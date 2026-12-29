package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto"
	"crypto/hmac"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// GitHub is its REST API, as the App (or, for a dashboard without one, with a token of the owner's).
type GitHub struct {
	api    string
	token  string // GITHUB_TOKEN; empty when there is an App
	app    func() *App
	client *http.Client

	mu     sync.Mutex
	pass   string // the installation's token
	until  time.Time
	grants map[string]string // what that token may do
	cached map[string]answer // by URL: what GitHub says has not changed costs nothing of the rate limit
	budget int               // requests that are left of this hour's
	full   time.Time         // when there are as many as ever again

	lane chan struct{} // what is read in the background, so many at a time
}

type answer struct {
	tag  string
	body []byte
	at   time.Time
}

type lane struct{}

// behind marks what nobody waits for: it goes through a lane of its own, so that it never holds up a page
// or something that was pressed, and GitHub is not asked a hundred things at once.
func behind(ctx context.Context) context.Context { return context.WithValue(ctx, lane{}, true) }

// left is how many requests GitHub still takes this hour.
func (g *GitHub) left() int {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.full.IsZero() || time.Now().After(g.full) {
		return 5000
	}
	return g.budget
}

func (g *GitHub) spent(h http.Header) {
	if of := h.Get("X-RateLimit-Resource"); of != "" && of != "core" {
		return
	}
	n, err := strconv.Atoi(h.Get("X-RateLimit-Remaining"))
	until, err2 := strconv.ParseInt(h.Get("X-RateLimit-Reset"), 10, 64)
	if err == nil && err2 == nil {
		g.mu.Lock()
		g.budget, g.full = n, time.Unix(until, 0)
		g.mu.Unlock()
	}
}

// Refusal is what GitHub answered instead of doing what was asked.
type Refusal struct {
	Status  int
	Message string
}

func (r *Refusal) Error() string { return r.Message }

func newGitHub(api, token string, app func() *App) *GitHub {
	wire := http.DefaultTransport.(*http.Transport).Clone()
	wire.MaxIdleConnsPerHost = 32 // a connection that is kept is a handshake nobody waits for
	return &GitHub{api: strings.TrimRight(api, "/"), token: token, app: app, client: &http.Client{Timeout: 60 * time.Second, Transport: wire},
		cached: map[string]answer{}, lane: make(chan struct{}, 12)}
}

func itoa(n int64) string { return strconv.FormatInt(n, 10) }

// jwt proves to GitHub that this is the App, for ten minutes at most.
func (a *App) jwt(now time.Time) (string, error) {
	block, _ := pem.Decode([]byte(a.Key))
	if block == nil {
		return "", errors.New("the GitHub App's key is not a PEM file")
	}
	key, err := x509.ParsePKCS1PrivateKey(block.Bytes)
	if err != nil {
		other, err2 := x509.ParsePKCS8PrivateKey(block.Bytes)
		rsaKey, ok := other.(*rsa.PrivateKey)
		if err2 != nil || !ok {
			return "", fmt.Errorf("the GitHub App's key cannot be read: %w", err)
		}
		key = rsaKey
	}
	enc := base64.RawURLEncoding
	body := enc.EncodeToString([]byte(`{"alg":"RS256","typ":"JWT"}`)) + "." +
		enc.EncodeToString(fmt.Appendf(nil, `{"iat":%d,"exp":%d,"iss":"%d"}`, now.Add(-time.Minute).Unix(), now.Add(9*time.Minute).Unix(), a.ID))
	sum := sha256.Sum256([]byte(body))
	sig, err := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, sum[:])
	if err != nil {
		return "", err
	}
	return body + "." + enc.EncodeToString(sig), nil
}

var errNoApp = errors.New("the dashboard is not connected to GitHub yet")

func (g *GitHub) credential(ctx context.Context) (string, error) {
	if g.token != "" {
		return g.token, nil
	}
	app := g.app()
	if app == nil {
		return "", errNoApp
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.pass != "" && time.Until(g.until) > 5*time.Minute {
		return g.pass, nil
	}
	jwt, err := app.jwt(time.Now())
	if err != nil {
		return "", err
	}
	var installs []struct {
		ID     int64             `json:"id"`
		Grants map[string]string `json:"permissions"`
	}
	if err := g.do(ctx, http.MethodGet, "app/installations", jwt, nil, &installs); err != nil {
		return "", err
	}
	if len(installs) == 0 {
		return "", errors.New("the GitHub App is not installed on any repository yet")
	}
	var pass struct {
		Token   string            `json:"token"`
		Expires time.Time         `json:"expires_at"`
		Grants  map[string]string `json:"permissions"`
	}
	if err := g.do(ctx, http.MethodPost, "app/installations/"+itoa(installs[0].ID)+"/access_tokens", jwt, less(installs[0].Grants), &pass); err != nil {
		return "", err
	}
	g.pass, g.until, g.grants = pass.Token, pass.Expires, pass.Grants
	return g.pass, nil
}

// rights are what the dashboard uses, and no more: the owner's App may do much besides, for the reconciler.
var rights = map[string]string{
	"metadata": "read", "contents": "write", "pull_requests": "write", "issues": "write",
	"actions": "write", "checks": "write", "statuses": "read", "actions_variables": "write", "workflows": "write",
}

// less is what a token is asked for: of what the App was granted, only what is used here. A branch rule or a secret is
// then out of reach of whatever goes wrong in this program. Nothing where GitHub did not say what was granted.
func less(granted map[string]string) any {
	ask := map[string]string{}
	for what, level := range rights {
		if had := granted[what]; had != "" {
			ask[what] = level
			if had == "read" {
				ask[what] = "read"
			}
		}
	}
	if len(ask) == 0 {
		return nil
	}
	return map[string]any{"permissions": ask}
}

// may says whether the App may write something, which the owner grants at GitHub.
func (g *GitHub) may(ctx context.Context, what string) bool {
	if g.token != "" {
		return false // a dashboard without an App has nobody to say it as
	}
	if _, err := g.credential(ctx); err != nil {
		return false
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.grants[what] == "write"
}

// reconnect forgets the token of the App there was before.
func (g *GitHub) reconnect() {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.pass, g.until, g.cached = "", time.Time{}, map[string]answer{}
}

func (g *GitHub) url(path string) string {
	if strings.HasPrefix(path, "https://") || strings.HasPrefix(path, "http://") {
		return path
	}
	return g.api + "/" + path
}

func (g *GitHub) request(ctx context.Context, method, path, auth string, body any) (*http.Response, error) {
	var in io.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		in = bytes.NewReader(data)
	}
	req, err := http.NewRequestWithContext(ctx, method, g.url(path), in)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	req.Header.Set("User-Agent", "standards-dashboard")
	if auth != "" {
		req.Header.Set("Authorization", "Bearer "+auth)
	}
	return g.client.Do(req)
}

func refusal(res *http.Response) error {
	data, _ := io.ReadAll(io.LimitReader(res.Body, 1<<16))
	var said struct {
		Message string            `json:"message"`
		Errors  []json.RawMessage `json:"errors"`
	}
	_ = json.Unmarshal(data, &said)
	if said.Message == "" {
		said.Message = http.StatusText(res.StatusCode)
	}
	return &Refusal{res.StatusCode, "GitHub: " + strings.Join(strings.Fields(said.Message), " ")}
}

func (g *GitHub) do(ctx context.Context, method, path, auth string, body, into any) error {
	res, err := g.request(ctx, method, path, auth, body)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode >= 300 {
		return refusal(res)
	}
	if into == nil {
		return nil
	}
	return json.NewDecoder(res.Body).Decode(into)
}

// Send changes something. It is never repeated: a second try could do it twice.
func (g *GitHub) Send(ctx context.Context, method, path string, body, into any) error {
	auth, err := g.credential(ctx)
	if err != nil {
		return err
	}
	return g.do(ctx, method, path, auth, body, into)
}

type rendered struct{}

// asHTML has GitHub render what people wrote as it does on its own pages: mentions, issue numbers,
// alerts, and pictures of a private repository, whose addresses hold for some minutes only.
func asHTML(ctx context.Context) context.Context { return context.WithValue(ctx, rendered{}, true) }

// Get reads, with GitHub's own word on whether what is known still holds.
func (g *GitHub) Get(ctx context.Context, path string, into any) error {
	auth, err := g.credential(ctx)
	if err != nil {
		return err
	}
	html, key := ctx.Value(rendered{}) != nil, path
	if html {
		key += " html"
	}
	if ctx.Value(lane{}) != nil {
		select {
		case g.lane <- struct{}{}:
			defer func() { <-g.lane }()
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	g.mu.Lock()
	known, have := g.cached[key]
	g.mu.Unlock()
	have = have && (!html || time.Since(known.at) < 2*time.Minute) // (the addresses of its pictures end)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, g.url(path), nil)
	if err != nil {
		return err
	}
	req.Header.Set("Accept", "application/vnd.github+json")
	if html {
		req.Header.Set("Accept", "application/vnd.github.full+json")
	}
	req.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	req.Header.Set("User-Agent", "standards-dashboard")
	req.Header.Set("Authorization", "Bearer "+auth)
	if have {
		req.Header.Set("If-None-Match", known.tag)
	}
	res, err := g.client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	g.spent(res.Header)
	if res.StatusCode == http.StatusNotModified && have {
		return json.Unmarshal(known.body, into)
	}
	if res.StatusCode >= 300 {
		return refusal(res)
	}
	data, err := io.ReadAll(res.Body)
	if err != nil {
		return err
	}
	if tag := res.Header.Get("ETag"); tag != "" && len(data) < 1<<20 {
		g.mu.Lock()
		if len(g.cached) > 4000 {
			g.cached = map[string]answer{}
		}
		g.cached[key] = answer{tag, data, time.Now()}
		g.mu.Unlock()
	}
	return json.Unmarshal(data, into)
}

// Pages reads a whole list. `key` is where GitHub keeps it in its answer, or empty.
func Pages[T any](ctx context.Context, g *GitHub, path, key string, most int) ([]T, error) {
	sep := "?"
	if strings.Contains(path, "?") {
		sep = "&"
	}
	var all []T
	for page := 1; len(all) < most; page++ {
		var some []T
		at := path + sep + "per_page=100&page=" + strconv.Itoa(page)
		if key == "" {
			if err := g.Get(ctx, at, &some); err != nil {
				return nil, err
			}
		} else {
			var in map[string]json.RawMessage
			if err := g.Get(ctx, at, &in); err != nil {
				return nil, err
			}
			if err := json.Unmarshal(in[key], &some); err != nil {
				return nil, err
			}
		}
		all = append(all, some...)
		if len(some) < 100 {
			break
		}
	}
	return all, nil
}

// Text reads something that is not JSON (a job's log, a pull request's diff).
func (g *GitHub) Text(ctx context.Context, path string, most int64) (string, error) {
	auth, err := g.credential(ctx)
	if err != nil {
		return "", err
	}
	res, err := g.request(ctx, http.MethodGet, path, auth, nil)
	if err != nil {
		return "", err
	}
	defer res.Body.Close()
	if res.StatusCode >= 300 {
		return "", refusal(res)
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, most))
	return string(data), err
}

// Raw reads a file of a repository as it is, where Text would be told about it.
func (g *GitHub) Raw(ctx context.Context, path string, most int64) ([]byte, error) {
	auth, err := g.credential(ctx)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, g.url(path), nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Accept", "application/vnd.github.raw+json")
	req.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	req.Header.Set("User-Agent", "standards-dashboard")
	req.Header.Set("Authorization", "Bearer "+auth)
	res, err := g.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode >= 300 {
		return nil, refusal(res)
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, most+1))
	if err == nil && int64(len(data)) > most {
		err = errNotThere // half a picture is none
	}
	return data, err
}

// Artifact is the files of a run's artifact.
func (g *GitHub) Artifact(ctx context.Context, repo string, id int64) (map[string][]byte, error) {
	text, err := g.Text(ctx, "repos/"+repo+"/actions/artifacts/"+itoa(id)+"/zip", 64<<20)
	if err != nil {
		return nil, err
	}
	z, err := zip.NewReader(strings.NewReader(text), int64(len(text)))
	if err != nil {
		return nil, err
	}
	out := map[string][]byte{}
	for _, f := range z.File {
		if !strings.HasSuffix(f.Name, ".json") {
			continue
		}
		r, err := f.Open()
		if err != nil {
			return nil, err
		}
		data, err := io.ReadAll(io.LimitReader(r, 64<<20))
		_ = r.Close()
		if err != nil {
			return nil, err
		}
		out[f.Name] = data
	}
	return out, nil
}

// signed says whether a webhook's body is from GitHub.
func signed(secret string, body []byte, header string) bool {
	given, ok := strings.CutPrefix(header, "sha256=")
	want, err := hex.DecodeString(given)
	if !ok || err != nil || secret == "" {
		return false
	}
	m := hmac.New(sha256.New, []byte(secret))
	m.Write(body)
	return hmac.Equal(m.Sum(nil), want)
}

// known is an App that exists already, from its number and a key of its own. GitHub is told to send its
// webhooks here, signed with a secret made now: the one it had cannot be read back.
func (g *GitHub) known(ctx context.Context, id int64, key, address string) (*App, error) {
	app := &App{ID: id, Key: strings.TrimSpace(strings.ReplaceAll(key, `\n`, "\n")) + "\n", WebhookSecret: random(32)}
	jwt, err := app.jwt(time.Now())
	if err != nil {
		return nil, errors.New("that is not the key GitHub made for the App: it is a file that ends in .pem")
	}
	var self struct {
		Slug  string `json:"slug"`
		Owner struct {
			Login string `json:"login"`
		} `json:"owner"`
		Permissions map[string]string `json:"permissions"`
	}
	var no *Refusal
	if err := g.do(ctx, http.MethodGet, "app", jwt, nil, &self); errors.As(err, &no) && (no.Status == 401 || no.Status == 404) {
		return nil, fmt.Errorf("GitHub has no App %d with this key", id)
	} else if err != nil {
		return nil, err
	}
	// Its webhook is about to be pointed here, which must not happen to an App of something else.
	for _, name := range []string{"contents", "pull_requests", "issues"} {
		if self.Permissions[name] != "write" {
			return nil, fmt.Errorf("the App %s is not a dashboard's: it may not write %s", self.Slug, strings.ReplaceAll(name, "_", " "))
		}
	}
	hook := map[string]string{"url": address + "/hooks/github", "content_type": "json", "insecure_ssl": "0", "secret": app.WebhookSecret}
	if err := g.do(ctx, http.MethodPatch, "app/hook/config", jwt, hook, nil); err != nil {
		return nil, fmt.Errorf("GitHub's webhooks could not be sent here: %w", err)
	}
	app.Slug, app.Owner = self.Slug, self.Owner.Login
	return app, nil
}

// manifest is the App GitHub makes when the owner presses "Create" on its page. Each permission is
// one the dashboard uses, and no more.
func manifest(address string, name string) map[string]any {
	return map[string]any{
		"name": name, "url": address, "public": false,
		"redirect_url":        address + "/setup/github",
		"hook_attributes":     map[string]any{"url": address + "/hooks/github", "active": true},
		"default_permissions": rights,
		"default_events":      hookEvents,
	}
}

// hookEvents is what an App tells the dashboard of. Without one of them what it would say is seen by the
// next look only.
var hookEvents = []string{"pull_request", "pull_request_review", "issue_comment", "check_run", "workflow_job", "workflow_run", "status", "push", "release", "repository"}

// adopt turns the code GitHub sent the browser back with into the App's key.
func (g *GitHub) adopt(ctx context.Context, code string) (*App, error) {
	var made struct {
		ID            int64  `json:"id"`
		Slug          string `json:"slug"`
		PEM           string `json:"pem"`
		WebhookSecret string `json:"webhook_secret"`
		Owner         struct {
			Login string `json:"login"`
		} `json:"owner"`
	}
	if err := g.do(ctx, http.MethodPost, "app-manifests/"+url.PathEscape(code)+"/conversions", "", nil, &made); err != nil {
		return nil, err
	}
	return &App{ID: made.ID, Slug: made.Slug, Owner: made.Owner.Login, Key: made.PEM, WebhookSecret: made.WebhookSecret}, nil
}

// Hooks is how GitHub's webhooks fare on their way here.
type Hooks struct {
	App     bool      `json:"app"`               // there is an App; a token alone has no webhooks
	Heard   time.Time `json:"heard,omitzero"`    // when the last one came, to the minute
	Trouble string    `json:"trouble,omitempty"` // why they do not come, or not all of them
	Checks  bool      `json:"checks"`            // the App may write checks, so that a green pull request need not wait for its last job (gate.go)
	Every   int       `json:"every"`             // seconds between two looks, which is how old anything can be without them
}

// hooks asks GitHub what became of the webhooks it sent last.
func (w *Watcher) hooks(ctx context.Context) Hooks {
	w.state.mu.RLock()
	h := Hooks{Heard: w.state.Heard.Truncate(time.Minute)}
	w.state.mu.RUnlock()
	h.Every = w.every()
	app := w.gh.app()
	if app == nil || w.gh.token != "" {
		return h
	}
	h.App, h.Checks = true, w.gh.may(ctx, "checks")
	jwt, err := app.jwt(time.Now())
	if err != nil {
		return h
	}
	var sent []struct {
		At     time.Time `json:"delivered_at"`
		Status string    `json:"status"`
		Code   int       `json:"status_code"`
	}
	var self struct {
		Events []string `json:"events"`
	}
	if together(func() error { return w.gh.do(ctx, http.MethodGet, "app/hook/deliveries?per_page=20", jwt, nil, &sent) },
		func() error { return w.gh.do(ctx, http.MethodGet, "app", jwt, nil, &self) }) != nil {
		return h // GitHub does not say; nothing is claimed
	}
	switch lacks := without(hookEvents, self.Events); {
	case len(sent) > 0 && (sent[0].Code < 200 || sent[0].Code > 299):
		h.Trouble = "GitHub's webhooks do not arrive: " + unheard(sent[0].Code, sent[0].Status)
	case len(sent) == 0 && h.Heard.IsZero():
		h.Trouble = "GitHub has not sent a webhook yet. If something was pushed since, see that the App's webhook is active."
	case len(lacks) > 0:
		h.Trouble = "The App does not hear of: " + strings.Join(lacks, ", ") + ". Tick them under Permissions & events, Subscribe to events."
	}
	return h
}

func without(all, those []string) []string {
	out := []string{}
	for _, x := range all {
		if !slices.Contains(those, x) {
			out = append(out, x)
		}
	}
	return out
}

func unheard(code int, status string) string {
	switch {
	case code == 401:
		return "they are not signed with this dashboard's secret (401). Is the App another dashboard's?"
	case code >= 300 && code < 400 || code == 403:
		return fmt.Sprintf("something in front of the dashboard asks them to sign in (%d). Let /hooks through without a sign-in.", code)
	case code == 0:
		return "the dashboard's address cannot be reached from the internet (" + status + ")."
	}
	return fmt.Sprintf("the dashboard's address answers them with %d.", code)
}
