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
	cached map[string]answer // by URL: what GitHub says has not changed costs nothing of the rate limit
}

type answer struct {
	tag  string
	body []byte
}

// Refusal is what GitHub answered instead of doing what was asked.
type Refusal struct {
	Status  int
	Message string
}

func (r *Refusal) Error() string { return r.Message }

func newGitHub(api, token string, app func() *App) *GitHub {
	return &GitHub{api: strings.TrimRight(api, "/"), token: token, app: app, client: &http.Client{Timeout: 60 * time.Second}, cached: map[string]answer{}}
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
		ID int64 `json:"id"`
	}
	if err := g.do(ctx, http.MethodGet, "app/installations", jwt, nil, &installs); err != nil {
		return "", err
	}
	if len(installs) == 0 {
		return "", errors.New("the GitHub App is not installed on any repository yet")
	}
	var pass struct {
		Token   string    `json:"token"`
		Expires time.Time `json:"expires_at"`
	}
	if err := g.do(ctx, http.MethodPost, "app/installations/"+itoa(installs[0].ID)+"/access_tokens", jwt, nil, &pass); err != nil {
		return "", err
	}
	g.pass, g.until = pass.Token, pass.Expires
	return g.pass, nil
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
	html := ctx.Value(rendered{}) != nil
	g.mu.Lock()
	known, have := g.cached[path]
	g.mu.Unlock()
	have = have && !html // (an answer from before would have pictures that are gone)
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
	if tag := res.Header.Get("ETag"); tag != "" && !html && len(data) < 1<<20 {
		g.mu.Lock()
		if len(g.cached) > 4000 {
			g.cached = map[string]answer{}
		}
		g.cached[path] = answer{tag, data}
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

// manifest is the App GitHub makes when the owner presses "Create" on its page. Each permission is
// one the dashboard uses, and no more. App names are unique across GitHub: where this one is taken,
// GitHub's page says so and lets the owner change it.
func manifest(address string) map[string]any {
	return map[string]any{
		"name": "Standards Dashboard", "url": address, "public": false,
		"redirect_url":    address + "/setup/github",
		"hook_attributes": map[string]any{"url": address + "/hooks/github", "active": true},
		"default_permissions": map[string]string{
			"metadata": "read", "contents": "write", "pull_requests": "write", "issues": "write",
			"actions": "write", "checks": "read", "statuses": "read", "actions_variables": "write", "workflows": "write",
		},
		"default_events": []string{"pull_request", "pull_request_review", "issue_comment", "check_run", "workflow_job", "workflow_run", "status", "push", "release", "repository"},
	}
}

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
