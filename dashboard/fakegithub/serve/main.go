// serve runs the fake on its own: go run ./fakegithub/serve, then start the dashboard with
// GITHUB_API=http://localhost:8081 GITHUB_TOKEN=FAKE. With DASHBOARD, the address of that dashboard, the
// run that goes on also sends what its tests do. With SLOW (300ms), every answer takes that long, to look
// at what is on the page meanwhile.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"time"

	"standards/dashboard/fakegithub"
)

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8081"
	}
	fake := fakegithub.New(time.Now())
	if to := os.Getenv("DASHBOARD"); to != "" {
		go play(to, "http://localhost:"+port, fake.Going)
	}
	slow, _ := time.ParseDuration(os.Getenv("SLOW"))
	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(slow)
		fake.ServeHTTP(w, r)
	})))
}

func send(url, token string, body, into any) error {
	raw, _ := json.Marshal(body)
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
