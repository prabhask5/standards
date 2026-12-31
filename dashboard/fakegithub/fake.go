// Package fakegithub answers the way GitHub's API does, for the few repositories of an invented owner.
// The dashboard's tests run against it, and `go run ./fakegithub/serve` starts it for looking at the
// interface without an account.
package fakegithub

import (
	"archive/zip"
	"bytes"
	"cmp"
	"crypto"
	crand "crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"math/rand/v2"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

type M = map[string]any

const Owner = "alex"

// GitHub is the whole fake: what it holds is in plain maps, shaped as GitHub answers them.
type GitHub struct {
	mu          sync.Mutex
	Now         time.Time
	repos       []M
	files       map[string]string // owner/name/path → text
	runs        map[string][]M
	jobs        map[int64][]M
	notes       map[int64][]M // annotations, by job
	reconciles  []M
	artifacts   map[int64]map[string][]byte // run → artifact's name → its JSON file
	Earlier     map[int64][]byte            // the record of an attempt before
	pulls       map[string][]M
	issues      map[string][]M
	talk        map[string][]M // "owner/name#7/comments", …/reviews, …/line
	diffs       map[string][]M
	checks      map[string][]M  // commit → its check runs
	Merges      map[string]M    // commits that are merges, whole
	Unmerged    map[string]bool // commits the default branch does not have
	release     map[string]M
	variables   map[string]string
	Going       int64 // the run that is going on
	commits     []M
	Channel     string
	Speaks      int64               // the App whose checks are made
	Refuse      int                 // so many merges are refused for the moment
	OldFlow     bool                // every ci.yml is from before a nightly could be checked
	Own         string              // the owner's settings: standard.toml of their standards repository
	Framework   string              // framework.json of it, where it is a copy
	Secret      string              // the name of a repository that is private
	Dispatched  []string            // every workflow that was started: "alex/atlas ci.yml mode=nightly"
	Calls       []string            // every change that was asked for: "PUT repos/…/merge"
	Asked       []string            // everything that was read: "GET repos/…/pulls/7"
	Before      func(path string)   // runs before something is read, as if it happened meanwhile
	Sent        []M                 // what became of the App's webhooks, the newest first
	Events      []string            // what the App is subscribed to
	Permissions M                   // and what it may do
	Hook        M                   // where its webhooks go
	Broken      bool                // answers 502 to everything
	Machines    []map[string]string // what each machine was started with
	Refs        map[string]string   // names that are neither a branch nor a tag, as owner/name/refs/…
	Tarball     []byte              // what a repository's files are, packed
	App         map[string][]M      // by repository: the commits that changed its iPhone app and are in no version of it
	Branches    map[string]string   // owner/name/branch → its commit
	mux         *http.ServeMux
	ids         int64
	rnd         *rand.Rand
}

func (g *GitHub) id() int64 { g.ids++; return g.ids }

func (g *GitHub) sha() string {
	const hex = "0123456789abcdef"
	b := make([]byte, 40)
	for i := range b {
		b[i] = hex[g.rnd.IntN(16)]
	}
	return string(b)
}

func (g *GitHub) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.Broken {
		answer(w, 502, M{"message": "Server Error"})
		return
	}
	if strings.HasSuffix(r.URL.Path, "/.well-known/jwks") { // its own, and the apps' page's when that is served beside it
		answer(w, 200, M{"keys": []M{{"kid": "k1", "kty": "RSA", "alg": "RS256", "n": base64.RawURLEncoding.EncodeToString(signer.N.Bytes()), "e": "AQAB"}}})
		return
	}
	if r.Header.Get("Authorization") == "" && !strings.HasPrefix(r.URL.Path, "/app-manifests/") {
		answer(w, 401, M{"message": "Requires authentication"})
		return
	}
	if r.Method != http.MethodGet {
		g.Calls = append(g.Calls, r.Method+" "+r.URL.Path[1:])
	} else {
		g.Asked = append(g.Asked, "GET "+r.URL.Path[1:])
	}
	g.mux.ServeHTTP(w, r)
	if r.Method == http.MethodGet && g.Before != nil { // (the answer is made, and has not arrived)
		g.Before(r.URL.Path[1:])
	}
}

// Key is what Sign signs with.
func Key() *rsa.PublicKey { return &signer.PublicKey }

var signer, _ = rsa.GenerateKey(crand.Reader, 2048)

// Sign makes the word GitHub signs for a job of a run, for whoever `claims` says.
func Sign(claims M) string {
	part := func(v M) string {
		raw, _ := json.Marshal(v)
		return base64.RawURLEncoding.EncodeToString(raw)
	}
	said := part(M{"alg": "RS256", "kid": "k1"}) + "." + part(claims)
	sum := sha256.Sum256([]byte(said))
	sig, _ := rsa.SignPKCS1v15(crand.Reader, signer, crypto.SHA256, sum[:])
	return said + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func answer(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if v != nil {
		_ = json.NewEncoder(w).Encode(v)
	}
}

func page(r *http.Request, all []M) []M {
	n, _ := strconv.Atoi(r.URL.Query().Get("page"))
	from := min(max(0, n-1)*100, len(all))
	return append([]M{}, all[from:min(from+100, len(all))]...)
}

func (g *GitHub) routes() {
	m := http.NewServeMux()
	g.mux = m
	repo := func(r *http.Request) string { return r.PathValue("o") + "/" + r.PathValue("n") }
	number := func(r *http.Request, k string) int64 { n, _ := strconv.ParseInt(r.PathValue(k), 10, 64); return n }
	gone := func(w http.ResponseWriter) { answer(w, 404, M{"message": "Not Found"}) }
	pull := func(r *http.Request) M {
		for _, p := range g.pulls[repo(r)] {
			if int64(p["number"].(int)) == number(r, "k") {
				return p
			}
		}
		return nil
	}
	m.HandleFunc("GET /user/repos", func(w http.ResponseWriter, r *http.Request) { answer(w, 200, page(r, g.repos)) })
	m.HandleFunc("GET /installation/repositories", func(w http.ResponseWriter, r *http.Request) { answer(w, 200, M{"repositories": page(r, g.repos)}) })
	m.HandleFunc("GET /app/installations", func(w http.ResponseWriter, _ *http.Request) { answer(w, 200, []M{{"id": 1}}) })
	m.HandleFunc("POST /app/installations/{id}/access_tokens", func(w http.ResponseWriter, _ *http.Request) {
		answer(w, 201, M{"token": "FAKE-installation", "expires_at": time.Now().Add(time.Hour), "permissions": g.Permissions})
	})
	m.HandleFunc("GET /app", func(w http.ResponseWriter, _ *http.Request) {
		answer(w, 200, M{"slug": "dash", "events": g.Events, "owner": M{"login": Owner}, "permissions": g.Permissions})
	})
	m.HandleFunc("PATCH /app/hook/config", func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewDecoder(r.Body).Decode(&g.Hook)
		answer(w, 200, g.Hook)
	})
	m.HandleFunc("GET /app/hook/deliveries", func(w http.ResponseWriter, _ *http.Request) { answer(w, 200, append([]M{}, g.Sent...)) })
	const base = "/repos/{o}/{n}/"
	// git's own objects, as far as a commit is made of them without git: a commit's files are kept under its name.
	m.HandleFunc("POST "+base+"git/{kind}", func(w http.ResponseWriter, r *http.Request) {
		var in struct {
			Content, Tree, Ref, SHA string
		}
		raw, _ := io.ReadAll(r.Body)
		_ = json.Unmarshal(raw, &in)
		sha := g.sha()
		switch r.PathValue("kind") {
		case "blobs":
			text, _ := base64.StdEncoding.DecodeString(in.Content)
			g.files["blob "+sha] = string(text)
		case "trees":
			var t struct{ Tree []struct{ Path, SHA string } }
			_ = json.Unmarshal(raw, &t)
			for _, f := range t.Tree {
				g.files[sha+"/"+f.Path] = g.files["blob "+f.SHA]
			}
		case "commits":
			for k, v := range g.files {
				if name, ok := strings.CutPrefix(k, in.Tree+"/"); ok {
					g.files[sha+"/"+name] = v
				}
			}
		case "refs":
			g.files[repo(r)+" "+in.Ref] = in.SHA
		}
		answer(w, 201, M{"sha": sha})
	})
	m.HandleFunc("PATCH "+base+"git/refs/heads/{branch...}", func(w http.ResponseWriter, r *http.Request) {
		at := repo(r) + " refs/heads/" + r.PathValue("branch")
		if g.files[at] == "" {
			answer(w, 422, M{"message": "Reference does not exist"})
			return
		}
		var in struct{ SHA string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		g.files[at] = in.SHA
		answer(w, 200, M{})
	})
	m.HandleFunc("GET /repos/"+Owner+"/standards/contents/framework.json", func(w http.ResponseWriter, _ *http.Request) {
		if g.Framework == "" {
			gone(w)
			return
		}
		answer(w, 200, M{"content": base64.StdEncoding.EncodeToString([]byte(g.Framework))})
	})
	m.HandleFunc("GET /repos/"+Owner+"/standards/contents/standard.toml", func(w http.ResponseWriter, _ *http.Request) {
		if g.Own == "" {
			gone(w)
			return
		}
		answer(w, 200, M{"content": base64.StdEncoding.EncodeToString([]byte(g.Own)), "sha": strconv.Itoa(len(g.Own))})
	})
	m.HandleFunc("PUT /repos/"+Owner+"/standards/contents/standard.toml", func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Content, SHA string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		if in.SHA != strconv.Itoa(len(g.Own)) {
			answer(w, 409, M{"message": "standard.toml does not match"})
			return
		}
		text, _ := base64.StdEncoding.DecodeString(in.Content)
		g.Own = string(text)
		answer(w, 200, M{})
	})
	m.HandleFunc("GET "+base+"contents/{path...}", func(w http.ResponseWriter, r *http.Request) {
		text, ok := g.files[repo(r)+"/"+r.PathValue("path")]
		if ref := r.URL.Query().Get("ref"); ref != "" && !ok {
			text, ok = g.files[ref+"/"+r.PathValue("path")]
		}
		if !ok {
			gone(w)
			return
		}
		if strings.Contains(r.Header.Get("Accept"), "raw") {
			_, _ = w.Write([]byte(text))
			return
		}
		answer(w, 200, M{"content": base64.StdEncoding.EncodeToString([]byte(text))})
	})
	m.HandleFunc("GET "+base+"actions/workflows/ci.yml/runs", func(w http.ResponseWriter, r *http.Request) {
		answer(w, 200, M{"workflow_runs": append([]M{}, g.runs[repo(r)]...)})
	})
	m.HandleFunc("POST "+base+"actions/workflows/{file}/dispatches", func(w http.ResponseWriter, r *http.Request) {
		var in struct {
			Ref    string
			Inputs map[string]string
		}
		_ = json.NewDecoder(r.Body).Decode(&in)
		if g.OldFlow && in.Inputs["night"] != "" {
			answer(w, 422, M{"message": "Unexpected inputs provided: [\"night\"]"})
			return
		}
		said := []string{}
		for _, k := range slices.Sorted(maps.Keys(in.Inputs)) {
			said = append(said, k+"="+in.Inputs[k])
		}
		g.Dispatched = append(g.Dispatched, repo(r)+" "+r.PathValue("file")+" "+strings.Join(said, " "))
		var started M
		if name := repo(r); r.PathValue("file") == "ci.yml" {
			id, title := g.id()+7000, "CI"
			if s := in.Inputs["suite"]; s != "" {
				title = "One suite, " + s
				if in.Inputs["night"] != "" {
					title = "Nightly fix: " + s
				}
			}
			if s := in.Inputs["system"]; s != "" {
				title = "Machine (" + s + ")"
				g.Machines = append(g.Machines, in.Inputs)
				started = M{"workflow_run_id": id}
			}
			if s := in.Inputs["release"]; s != "" {
				title = "Release (" + s + ")"
			}
			now := time.Now().UTC().Truncate(time.Second)
			g.runs[name] = append([]M{{"id": id, "run_attempt": 1, "display_title": title, "head_branch": in.Ref, "head_sha": g.sha(), "event": "workflow_dispatch", "status": "queued",
				"created_at": now, "run_started_at": now, "updated_at": now, "html_url": fmt.Sprintf("https://github.com/%s/actions/runs/%d", name, id), "pull_requests": []M{}}}, g.runs[name]...)
		}
		if started != nil {
			answer(w, 200, started)
			return
		}
		answer(w, 204, nil)
	})
	m.HandleFunc("GET "+base+"actions/runs", func(w http.ResponseWriter, r *http.Request) { // every workflow's
		some := page(r, g.runs[repo(r)])
		for i, x := range some {
			some[i] = maps.Clone(x)
			some[i]["path"] = ".github/workflows/ci.yml"
		}
		answer(w, 200, M{"workflow_runs": some})
	})
	m.HandleFunc("GET "+base+"actions/workflows/reconcile.yml/runs", func(w http.ResponseWriter, r *http.Request) {
		answer(w, 200, M{"workflow_runs": page(r, g.reconciles)})
	})
	m.HandleFunc("GET "+base+"check-runs/{job}/annotations", func(w http.ResponseWriter, r *http.Request) {
		answer(w, 200, g.notes[number(r, "job")])
	})
	m.HandleFunc("GET "+base+"actions/runs/{run}/jobs", func(w http.ResponseWriter, r *http.Request) {
		answer(w, 200, M{"jobs": page(r, g.jobs[number(r, "run")])})
	})
	m.HandleFunc("GET "+base+"actions/runs/{run}/artifacts", func(w http.ResponseWriter, r *http.Request) {
		out := []M{}
		for name := range g.artifacts[number(r, "run")] {
			if want := r.URL.Query().Get("name"); want == "" || want == name {
				out = append(out, M{"id": number(r, "run")*100 + int64(slices.Index(g.names(number(r, "run")), name)), "name": name, "expired": false, "created_at": time.Now().UTC()})
			}
		}
		if g.Earlier[number(r, "run")] != nil { // GitHub gives the newest first
			out = append(out, M{"id": number(r, "run")*100 + 99, "name": "standards-record", "expired": false, "created_at": time.Now().UTC().Add(-time.Hour)})
		}
		answer(w, 200, M{"artifacts": out})
	})
	m.HandleFunc("GET "+base+"actions/artifacts/{id}/zip", func(w http.ResponseWriter, r *http.Request) {
		run, at := number(r, "id")/100, int(number(r, "id")%100)
		name, data := "standards-record", g.Earlier[run]
		if at != 99 {
			name = g.names(run)[at]
			data = g.artifacts[run][name]
		}
		file := strings.TrimPrefix(name, "standards-") + ".json"
		var b bytes.Buffer
		z := zip.NewWriter(&b)
		f, _ := z.Create(file)
		_, _ = f.Write(data)
		_ = z.Close()
		_, _ = w.Write(b.Bytes())
	})
	m.HandleFunc("GET "+base+"actions/jobs/{job}/logs", func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprintf(w, "2026-12-01T10:00:00.0000000Z Job %d\n2026-12-01T10:00:01.0000000Z \x1b[31mthe order was not kept\x1b[0m\n", number(r, "job"))
	})
	m.HandleFunc("POST "+base+"actions/runs/{run}/{what}", func(w http.ResponseWriter, r *http.Request) { // done a moment later, as GitHub does
		if x := g.Run(repo(r), number(r, "run")); x != nil {
			what := r.PathValue("what")
			time.AfterFunc(time.Second, func() {
				g.Set(func() {
					if what == "cancel" || what == "force-cancel" {
						x["status"], x["conclusion"], x["updated_at"] = "completed", "cancelled", time.Now().UTC()
						return
					}
					now := time.Now().UTC()
					x["run_attempt"], x["status"], x["conclusion"], x["run_started_at"] = x["run_attempt"].(int)+1, "queued", nil, now
					for _, j := range g.jobs[number(r, "run")] { // each is listed anew; one that passed keeps its times
						j["created_at"] = now
						if what != "rerun-failed-jobs" || j["conclusion"] != "success" {
							j["status"], j["conclusion"], j["started_at"], j["completed_at"] = "queued", nil, nil, nil
						}
					}
				})
			})
		}
		answer(w, 201, M{})
	})
	m.HandleFunc("GET "+base+"actions/runs/{run}", func(w http.ResponseWriter, r *http.Request) {
		if x := maps.Clone(g.Run(repo(r), number(r, "run"))); x != nil {
			if x["referenced_workflows"] == nil {
				x["referenced_workflows"] = []M{{"path": Owner + "/standards/.github/workflows/standards.yml@v2"}}
			}
			answer(w, 200, x)
			return
		}
		gone(w)
	})
	m.HandleFunc("GET /repos/{o}/{n}", func(w http.ResponseWriter, r *http.Request) {
		for _, x := range g.repos {
			if x["full_name"] == repo(r) {
				x := maps.Clone(x)
				if r.PathValue("n") == g.Secret {
					x["private"], x["id"] = true, 77
				}
				answer(w, 200, x)
				return
			}
		}
		gone(w)
	})
	m.HandleFunc("GET "+base+"actions/variables/{name}", func(w http.ResponseWriter, r *http.Request) {
		v, ok := g.variables[repo(r)+"/"+r.PathValue("name")]
		if !ok {
			gone(w)
			return
		}
		answer(w, 200, M{"name": r.PathValue("name"), "value": v})
	})
	variable := func(w http.ResponseWriter, r *http.Request) {
		var in struct{ Name, Value string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		g.variables[repo(r)+"/"+in.Name] = in.Value
		answer(w, 201, nil)
	}
	m.HandleFunc("POST "+base+"actions/variables", variable)
	m.HandleFunc("PATCH "+base+"actions/variables/{name}", func(w http.ResponseWriter, r *http.Request) {
		if _, there := g.variables[repo(r)+"/"+r.PathValue("name")]; !there {
			gone(w)
			return
		}
		variable(w, r)
	})
	m.HandleFunc("GET "+base+"pulls", func(w http.ResponseWriter, r *http.Request) {
		out := []M{}
		for _, p := range g.pulls[repo(r)] {
			if p["state"] == cmp.Or(r.URL.Query().Get("state"), "open") {
				out = append(out, p)
			}
		}
		if r.URL.Query().Get("sort") == "updated" {
			slices.SortStableFunc(out, func(a, b M) int { return b["updated_at"].(time.Time).Compare(a["updated_at"].(time.Time)) })
		}
		answer(w, 200, page(r, out))
	})
	m.HandleFunc("GET "+base+"pulls/{k}", func(w http.ResponseWriter, r *http.Request) {
		if p := pull(r); p != nil {
			answer(w, 200, p)
			return
		}
		gone(w)
	})
	m.HandleFunc("PATCH "+base+"pulls/{k}", func(w http.ResponseWriter, r *http.Request) {
		var in M
		_ = json.NewDecoder(r.Body).Decode(&in)
		p := pull(r)
		p["state"], p["closed_at"] = in["state"], nil
		if in["state"] == "closed" {
			p["closed_at"] = time.Now().UTC().Truncate(time.Second)
		}
		answer(w, 200, p)
	})
	m.HandleFunc("GET "+base+"pulls/{k}/commits", func(w http.ResponseWriter, r *http.Request) {
		p := g.Pull(repo(r), int(number(r, "k")))
		if p == nil {
			gone(w)
			return
		}
		some, _ := p["commits"].([]M)
		if some == nil {
			some = []M{{"sha": p["head"].(M)["sha"], "author": p["user"], "commit": M{"message": p["title"], "verification": M{"verified": true}}}}
		}
		answer(w, 200, page(r, some))
	})
	m.HandleFunc("PUT "+base+"pulls/{k}/merge", func(w http.ResponseWriter, r *http.Request) {
		if g.Refuse > 0 {
			g.Refuse--
			answer(w, 405, M{"message": "Base branch was modified. Review and try the merge again."})
			return
		}
		var in struct{ SHA string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		p := pull(r)
		if in.SHA != p["head"].(M)["sha"] {
			answer(w, 409, M{"message": "Head branch was modified. Review and try the merge again."})
			return
		}
		now := time.Now().UTC().Truncate(time.Second)
		p["state"], p["merged"], p["merged_at"], p["closed_at"] = "closed", true, now, now
		answer(w, 200, M{"merged": true})
	})
	m.HandleFunc("PUT "+base+"pulls/{k}/update-branch", func(w http.ResponseWriter, _ *http.Request) { answer(w, 202, M{}) })
	m.HandleFunc("GET "+base+"pulls/{k}/files", func(w http.ResponseWriter, r *http.Request) {
		answer(w, 200, page(r, g.diffs[repo(r)+"#"+r.PathValue("k")]))
	})
	for path, kind := range map[string]string{"issues/{k}/comments": "comments", "pulls/{k}/reviews": "reviews", "pulls/{k}/comments": "line"} {
		m.HandleFunc("GET "+base+path, func(w http.ResponseWriter, r *http.Request) {
			answer(w, 200, page(r, g.talk[repo(r)+"#"+r.PathValue("k")+"/"+kind]))
		})
	}
	m.HandleFunc("DELETE "+base+"git/refs/heads/{branch...}", func(w http.ResponseWriter, _ *http.Request) { answer(w, 204, nil) })
	m.HandleFunc("GET "+base+"commits/{sha}/check-runs", func(w http.ResponseWriter, r *http.Request) {
		answer(w, 200, M{"check_runs": page(r, g.checks[r.PathValue("sha")])})
	})
	m.HandleFunc("POST "+base+"check-runs", func(w http.ResponseWriter, r *http.Request) {
		if g.Permissions["checks"] != "write" {
			answer(w, 403, M{"message": "Resource not accessible by integration"})
			return
		}
		var in M
		_ = json.NewDecoder(r.Body).Decode(&in)
		in["id"], in["completed_at"], in["app"], in["html_url"] = g.id()+99000, time.Now().UTC(), M{"slug": "dash", "id": g.Speaks}, in["details_url"]
		sha := in["head_sha"].(string)
		g.checks[sha] = append(g.checks[sha], in)
		answer(w, 201, in)
	})
	m.HandleFunc("GET "+base+"compare/{ends...}", func(w http.ResponseWriter, r *http.Request) {
		_, head, _ := strings.Cut(r.PathValue("ends"), "...")
		answer(w, 200, M{"status": map[bool]string{true: "ahead", false: "behind"}[g.Unmerged[head]]})
	})
	m.HandleFunc("GET "+base+"commits/{sha}", func(w http.ResponseWriter, r *http.Request) {
		if c := g.Merges[r.PathValue("sha")]; c != nil {
			answer(w, 200, c)
			return
		}
		answer(w, 200, M{"sha": r.PathValue("sha"), "commit": M{"committer": M{"date": "2026-11-01T10:00:00Z"}}})
	})
	m.HandleFunc("GET "+base+"commits", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("path") == "ios" { // what changed the app
			answer(w, 200, append([]M{}, g.App[repo(r)]...))
			return
		}
		answer(w, 200, g.commits)
	})
	m.HandleFunc("GET "+base+"releases/latest", func(w http.ResponseWriter, r *http.Request) {
		if v := g.release[repo(r)]; v != nil {
			answer(w, 200, v)
			return
		}
		gone(w)
	})
	m.HandleFunc("PATCH "+base+"releases/{id}", func(w http.ResponseWriter, r *http.Request) {
		delete(g.release, repo(r))
		answer(w, 200, M{})
	})
	m.HandleFunc("GET "+base+"compare/{range}", func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.PathValue("range"), "iphone-v") {
			answer(w, 200, M{"commits": append([]M{{"sha": "of the server alone"}}, g.App[repo(r)]...)})
			return
		}
		answer(w, 200, M{"ahead_by": 4})
	})
	m.HandleFunc("GET "+base+"git/ref/heads/{branch...}", func(w http.ResponseWriter, r *http.Request) {
		if at := g.Branches[repo(r)+"/"+r.PathValue("branch")]; at != "" {
			answer(w, 200, M{"object": M{"sha": at}})
			return
		}
		gone(w)
	})
	m.HandleFunc("GET "+base+"issues", func(w http.ResponseWriter, r *http.Request) { answer(w, 200, page(r, g.issues[repo(r)])) })
	for _, at := range []string{"standards/machines/{which}", "heads/standards/{which}"} {
		m.HandleFunc("GET "+base+"git/ref/"+at, func(w http.ResponseWriter, r *http.Request) {
			name := "refs/" + strings.Replace(at, "{which}", r.PathValue("which"), 1)
			if at := cmp.Or(g.Refs[repo(r)+"/"+name], g.Branches[repo(r)+"/"+strings.TrimPrefix(name, "refs/heads/")]); at != "" {
				answer(w, 200, M{"ref": name, "object": M{"sha": at}})
				return
			}
			gone(w)
		})
		m.HandleFunc("DELETE "+base+"git/refs/"+at, func(w http.ResponseWriter, r *http.Request) {
			delete(g.Refs, repo(r)+"/refs/"+strings.Replace(at, "{which}", r.PathValue("which"), 1))
			answer(w, 204, nil)
		})
	}
	m.HandleFunc("GET "+base+"tarball/{branch...}", func(w http.ResponseWriter, r *http.Request) {
		if r.PathValue("branch") != "main" {
			gone(w)
			return
		}
		_, _ = w.Write(g.Tarball)
	})
	m.HandleFunc("GET "+base+"git/ref/tags/v2", func(w http.ResponseWriter, _ *http.Request) {
		answer(w, 200, M{"object": M{"sha": g.Channel}})
	})
	m.HandleFunc("PATCH "+base+"git/refs/tags/v2", func(w http.ResponseWriter, r *http.Request) {
		var in struct{ SHA string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		g.Channel = in.SHA
		answer(w, 200, M{})
	})
	m.HandleFunc("POST /graphql", func(w http.ResponseWriter, _ *http.Request) { answer(w, 200, M{"data": M{}}) })
	m.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) { gone(w) })
}

func (g *GitHub) names(run int64) []string {
	out := []string{}
	for n := range g.artifacts[run] {
		out = append(out, n)
	}
	slices.Sort(out)
	return out
}

// Did says whether a change was asked for.
func (g *GitHub) Did(call string) bool {
	g.mu.Lock()
	defer g.mu.Unlock()
	return slices.Contains(g.Calls, call)
}

// Push puts a commit with these files there, as git would, and answers its name.
func (g *GitHub) Push(files map[string]string) string {
	g.mu.Lock()
	defer g.mu.Unlock()
	sha := g.sha()
	for name, text := range files {
		g.files[sha+"/"+name] = text
	}
	return sha
}

// Branch is what a branch leads to, and one file of it.
func (g *GitHub) Branch(repo, branch, file string) (sha, text string) {
	g.mu.Lock()
	defer g.mu.Unlock()
	sha = g.files[repo+" refs/heads/"+branch]
	return sha, g.files[sha+"/"+file]
}

// Set changes what is held, under the lock.
func (g *GitHub) Set(f func()) {
	g.mu.Lock()
	defer g.mu.Unlock()
	f()
}

// Pull is one of its pull requests, to be changed inside Set.
func (g *GitHub) Pull(repo string, number int) M {
	for _, p := range g.pulls[repo] {
		if p["number"] == number {
			return p
		}
	}
	return nil
}

// Add gives a repository one more pull request. Call it inside Set.
func (g *GitHub) Add(repo string, pull M) { g.pulls[repo] = append(g.pulls[repo], pull) }

// Job adds one to a run. Hold the lock.
func (g *GitHub) Job(run int64, j M) {
	j["id"] = g.id() + 90000
	g.jobs[run] = append(g.jobs[run], j)
}

// Jobs are those of a run. Call it inside Set.
func (g *GitHub) Jobs(run int64) []M { return g.jobs[run] }

// Leave takes a repository away, as from the App. Call it inside Set.
func (g *GitHub) Leave(repo string) {
	g.repos = slices.DeleteFunc(slices.Clone(g.repos), func(r M) bool { return r["full_name"] == repo })
}

// LastJob is the one that was added last. Call it inside Set.
func (g *GitHub) LastJob(run int64) M { return g.jobs[run][len(g.jobs[run])-1] }

// Say adds a comment to a pull request. Call it inside Set.
func (g *GitHub) Say(repo string, number int, text string) {
	key := fmt.Sprintf("%s#%d/comments", repo, number)
	g.talk[key] = append(slices.Clone(g.talk[key]), M{"user": user("alex"), "body": text, "body_html": "<p>" + text + "</p>", "created_at": time.Now().UTC(), "html_url": "https://github.com/" + repo})
}

// Released gives a repository a newer release. Call it inside Set.
func (g *GitHub) Released(repo, tag string) {
	g.release[repo] = M{"id": g.id(), "tag_name": tag, "published_at": time.Now().UTC(), "html_url": "https://github.com/" + repo + "/releases/tag/" + tag}
}

// Reconciled is a run of the reconciler that has ended, by schedule or as somebody started it, with what its job says
// went wrong.
func (g *GitHub) Reconciled(repo string, id int64, conclusion, event, who, title, message string) {
	g.Set(func() {
		now := time.Now().UTC()
		g.reconciles = append([]M{{"id": id, "conclusion": conclusion, "status": "completed", "event": event, "actor": M{"type": who}, "updated_at": now, "created_at": now,
			"html_url": fmt.Sprintf("https://github.com/%s/actions/runs/%d", repo, id)}}, g.reconciles...)
		g.jobs[id] = []M{{"id": id * 10, "name": "reconcile", "status": "completed", "conclusion": conclusion, "created_at": now, "started_at": now, "completed_at": now.Add(time.Minute), "runner_name": "GitHub Actions 6"}}
		g.notes[id*10] = []M{{"annotation_level": "notice", "title": "x", "message": "y"}, {"annotation_level": "failure", "title": title, "message": message}}
	})
}

// Notes are what a job said of itself. Call it inside Set.
func (g *GitHub) Notes(job int64, all ...M) { g.notes[job] = all }

// Issues are the open issues of a repository from now on.
func (g *GitHub) Issues(repo string, all ...M) { g.Set(func() { g.issues[repo] = all }) }

// Run is one of its runs, to be changed inside Set.
func (g *GitHub) Run(repo string, id int64) M {
	for _, r := range g.runs[repo] {
		if r["id"] == id {
			return r
		}
	}
	return nil
}

// Newest is a repository's run that began last. Call it inside Set.
func (g *GitHub) Newest(repo string) M { return g.runs[repo][0] }

// Again ends a run that failed as one that passed when it was started again: it has two records then.
func (g *GitHub) Again(repo string, id int64) {
	g.Set(func() {
		x := g.Run(repo, id)
		var said M
		old := g.artifacts[id]["standards-record"]
		_ = json.Unmarshal(old, &said)
		said["outcome"] = "passed"
		for _, j := range said["jobs"].([]any) {
			for _, t := range j.(M)["tests"].([]any) {
				t.(M)["verdict"] = "passed"
			}
		}
		g.artifact(id, "standards-record", said)
		g.Earlier = map[int64][]byte{id: old}
		x["run_attempt"], x["status"], x["conclusion"] = x["run_attempt"].(int)+1, "completed", "success"
		x["run_started_at"], x["updated_at"] = time.Now().UTC().Add(-time.Minute), time.Now().UTC()
	})
}

// SetVariable is a variable another program wrote.
func (g *GitHub) SetVariable(repo, name, value string) {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.variables[repo+"/"+name] = value
}

// Variable is what a repository's variable holds.
func (g *GitHub) Variable(repo, name string) string {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.variables[repo+"/"+name]
}

// File puts a file into a repository, at every commit of it.
func (g *GitHub) File(repo, path, text string) { g.files[repo+"/"+path] = text }

// Text is what a file says.
func (g *GitHub) Text(repo, path string) string { return g.files[repo+"/"+path] }

// Began puts a run into a repository, as the newest, with its jobs.
func (g *GitHub) Began(repo string, run M, jobs ...M) {
	g.runs[repo] = append([]M{run}, g.runs[repo]...)
	g.jobs[run["id"].(int64)] = jobs
}

// Old is a run from before GitHub's last ones: only who asks for it by itself gets it. Call it inside Set.
func (g *GitHub) Old(repo string, run M) { g.runs[repo] = append(g.runs[repo], run) }

// Open adds a pull request whose CI stands as `ci` says: passed, failed, running, or nothing yet. Call it inside Set.
func (g *GitHub) Open(repo string, number int, title, author, branch, ci string) {
	commit := g.sha()
	g.open(strings.TrimPrefix(repo, Owner+"/"), number, title, author, branch, commit, "clean", time.Now().UTC())
	if ci == "" {
		return
	}
	check := M{"id": g.id() + 95000, "name": "ci / required", "status": "completed", "conclusion": map[string]any{"passed": "success", "failed": "failure"}[ci], "head_sha": commit,
		"started_at": time.Now().UTC(), "completed_at": time.Now().UTC(), "app": M{"slug": "github-actions"}, "html_url": "https://github.com/" + repo}
	if ci == "running" {
		check["status"], check["name"] = "in_progress", "ci / unit"
	}
	g.checks[commit] = append(g.checks[commit], check)
}

// Record is what a run left of itself. Call it inside Set.
func (g *GitHub) Record(run int64, said M) { g.artifact(run, "standards-record", said) }

// Checks are those of a commit with a name, the oldest first: how each ended.
func (g *GitHub) Checks(commit, name string) []string {
	g.mu.Lock()
	defer g.mu.Unlock()
	out := []string{}
	for _, c := range g.checks[commit] {
		if c["name"] == name {
			said, _ := c["conclusion"].(string)
			out = append(out, said)
		}
	}
	return out
}

// Merged says whether a pull request was merged.
func (g *GitHub) Merged(repo string, number int) (is bool) {
	g.Set(func() { is, _ = g.Pull(repo, number)["merged"].(bool) })
	return is
}

// Repository adds one that has nothing in it.
func (g *GitHub) Repository(r M) { g.Set(func() { g.repos = append(g.repos, r) }) }

// Changes says what a pull request changes.
func (g *GitHub) Changes(repo string, number int, files ...M) {
	g.diffs[fmt.Sprintf("%s/%s#%d", Owner, repo, number)] = files
}

// Forget takes away what was written under a pull request.
func (g *GitHub) Forget(repo string, number int) {
	delete(g.talk, fmt.Sprintf("%s/%s#%d/comments", Owner, repo, number))
}

// ChecksOf are all checks of a commit, the oldest first.
func (g *GitHub) ChecksOf(commit string) []M { return g.checks[commit] }

// Pass has a commit's CI have passed a moment ago.
func (g *GitHub) Pass(commit string) {
	g.checks[commit] = append(g.checks[commit], M{"id": g.id() + 99000, "name": "ci / required", "status": "completed", "conclusion": "success", "completed_at": time.Now().UTC(), "html_url": "https://github.com/", "app": M{"slug": "github-actions"}})
}
