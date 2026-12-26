// serve runs the fake on its own: go run ./fakegithub/serve, then start the dashboard with
// GITHUB_API=http://localhost:8081 GITHUB_TOKEN=FAKE. With DASHBOARD, the address of that dashboard, the
// run that goes on also sends what its tests do. With SLOW (300ms), every answer takes that long, to look
// at what is on the page meanwhile.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"log"
	"net/http"
	"os"
	"sync"
	"time"

	"standards/dashboard/fakegithub"
)

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8081"
	}
	fake := fakegithub.New(time.Now())
	apps := &page{at: "http://localhost:" + port, has: fakegithub.Board(time.Now())}
	if apps.to = os.Getenv("DASHBOARD"); apps.to != "" {
		fake.AppsAt(apps.at)
		go play(apps.to, apps.at, fake.Going)
		go func() {
			for apps.say() != nil {
				time.Sleep(time.Second)
			}
		}()
	}
	slow, _ := time.ParseDuration(os.Getenv("SLOW"))
	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(slow)
		if r.URL.Path == "/board" {
			apps.ServeHTTP(w, r)
			return
		}
		fake.ServeHTTP(w, r)
	})))
}

// page is where the invented owner's iPhone apps are installed from. A test reads what it has at /board, and
// has it say something else there.
type page struct {
	at, to string
	mu     sync.Mutex
	has    fakegithub.M
}

func (p *page) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method == http.MethodPost {
		now := fakegithub.M{}
		if json.NewDecoder(r.Body).Decode(&now) != nil {
			http.Error(w, "not a board", 400)
			return
		}
		p.mu.Lock()
		p.has = now
		p.mu.Unlock()
		if err := p.say(); err != nil {
			http.Error(w, err.Error(), 502)
			return
		}
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(p.has)
}

// say tells the dashboard, and gives it the icons it asks for: a square of one colour each.
func (p *page) say() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	word := fakegithub.Sign(fakegithub.M{"iss": p.at, "aud": "standards-dashboard", "exp": time.Now().Add(time.Minute).Unix()})
	var said struct{ Icons []string }
	if err := send(p.to+"/hooks/iphone", word, p.has, &said); err != nil {
		return err
	}
	for i, id := range said.Icons {
		square := image.NewPaletted(image.Rect(0, 0, 90, 90), color.Palette{color.RGBA{uint8(200 - i*90), 120, uint8(60 + i*90), 255}})
		var b bytes.Buffer
		if err := png.Encode(&b, square); err != nil {
			return err
		}
		if err := send(p.to+"/hooks/iphone?icon="+id, word, b.Bytes(), nil); err != nil {
			return err
		}
	}
	return nil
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
