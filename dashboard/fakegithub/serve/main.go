// serve runs the fake on its own: go run ./fakegithub/serve, then start the dashboard with
// GITHUB_API=http://localhost:8081 GITHUB_TOKEN=FAKE. With DASHBOARD, the address of that dashboard, the
// run that goes on also sends what its tests do. With SHELF, a directory, it writes the invented owner's iPhone
// apps there and ends: that is what a dashboard which starts with that directory has. With SLOW (300ms), every answer takes that long, to look
// at what is on the page meanwhile.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"standards/dashboard/fakegithub"
)

func main() {
	if dir := os.Getenv("SHELF"); dir != "" {
		if err := shelf(dir); err != nil {
			log.Fatal(err)
		}
		return
	}
	port := os.Getenv("PORT")
	if port == "" {
		port = "8081"
	}
	fake := fakegithub.New(time.Now())
	at, to := "http://localhost:"+port, os.Getenv("DASHBOARD")
	if to != "" {
		go play(to, at, fake.Going)
	}
	slow, _ := time.ParseDuration(os.Getenv("SLOW"))
	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(slow)
		if what, ok := strings.CutPrefix(r.URL.Path, "/signing/"); ok { // a run that signs says something, or brings an app
			signing(w, r, to+"/hooks/apps/ci/"+what, fakegithub.SignsApps(at))
			return
		}
		fake.ServeHTTP(w, r)
	})))
}

// signing hands on what a test says to the dashboard, as a run of standards' that signs apps.
func signing(w http.ResponseWriter, r *http.Request, to, word string) {
	req, err := http.NewRequest(http.MethodPost, to, r.Body)
	if err != nil {
		http.Error(w, err.Error(), 400)
		return
	}
	req.Header.Set("Authorization", "Bearer "+word)
	req.Header.Set("X-About", r.Header.Get("X-About"))
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		http.Error(w, err.Error(), 502)
		return
	}
	defer res.Body.Close()
	w.WriteHeader(res.StatusCode)
	_, _ = io.Copy(w, res.Body)
}

func shelf(dir string) error {
	raw, err := json.Marshal(fakegithub.Shelf(time.Now()))
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(dir, "icons"), 0o700); err != nil {
		return err
	}
	for i, id := range []string{"harbor", "lantern"} {
		if err := os.WriteFile(filepath.Join(dir, "icons", id+".png"), fakegithub.Icon(i), 0o600); err != nil {
			return err
		}
	}
	return os.WriteFile(filepath.Join(dir, "apps.json"), raw, 0o600)
}

func send(url, token string, body, into any) error {
	raw, is := body.([]byte)
	if !is {
		raw, _ = json.Marshal(body)
	}
	req, err := http.NewRequest(http.MethodPost, url, bytes.NewReader(raw))
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return fmt.Errorf("answered %d", res.StatusCode)
	}
	if into != nil {
		return json.NewDecoder(res.Body).Decode(into)
	}
	return nil
}

func play(to, me string, run int64) {
	repo := fakegithub.Owner + "/atlas"
	word := fakegithub.Sign(fakegithub.M{"iss": me + "/_services/token", "aud": "standards-dashboard", "exp": time.Now().Add(time.Hour).Unix(), "repository": repo,
		"run_id": fmt.Sprint(run), "job_workflow_ref": fakegithub.Owner + "/standards/.github/workflows/standards.yml@refs/tags/v2"})
	var got struct{ Token string }
	for send(to+"/hooks/run", word, struct{}{}, &got) != nil {
		time.Sleep(time.Second)
	}
	names := map[string][]string{
		"unit": {"legend::a_name_is_short", "legend::the_scale_is_round", "route::finds_the_shortest_way", "tiles::a_tile_is_read_once", "import::keeps_the_order", "legend::nothing_overlaps"},
		"e2e":  {"legend > opens from the map", "legend > closes with Escape", "search > finds a street", "map > zooms where the pointer is"},
	}
	for n := 0; ; n++ {
		for job, tests := range names {
			some := [][]any{}
			for i, t := range tests {
				verdict := "passed"
				if n == 1 && t == "legend::the_scale_is_round" {
					verdict = "failed"
				}
				if i == n%len(tests) || n < 1 {
					some = append(some, []any{t, verdict, 0.2 + float64(i)/7})
				}
			}
			_ = send(to+"/hooks/progress", got.Token, map[string]any{"repository": repo, "run_id": run, "job": job, "suite": job, "tests": some}, nil)
		}
		time.Sleep(1200 * time.Millisecond)
	}
}
