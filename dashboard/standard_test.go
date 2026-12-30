package main

import (
	"encoding/json"
	"net/http"
	"strings"
	"testing"
)

const ownText = `# mine
owner = "alex"

[people]
# who else
may_write = [
  "sam", # a friend
]

# about lantern
[repos.lantern]
skip = ["audit", "nightly"] # private
`

func TestOneSettingIsWrittenAndTheOthersStay(t *testing.T) {
	for _, x := range []struct {
		table, key string
		v          any
		old, new   string
	}{
		{"people", "may_write", []string{}, "may_write = [\n  \"sam\", # a friend\n]", "may_write = []"},
		{"updates", "when", "when I say so", "# private\n", "# private\n\n[updates]\nwhen = \"when I say so\"\n"},
		{"", "repositories", []string{"atlas"}, "owner = \"alex\"\n", "owner = \"alex\"\nrepositories = [\"atlas\"]\n"},
		{"repos\x00lantern", "skip", []string{"audit"}, `skip = ["audit", "nightly"] # private`, `skip = ["audit"]`},
		{"repos\x00lantern", "skip", nil, "\n# about lantern\n[repos.lantern]\nskip = [\"audit\", \"nightly\"] # private\n", "\n# about lantern\n"},
		{"repos\x00a.b", "skip", []string{"nightly"}, "# private\n", "# private\n\n[repos.\"a.b\"]\nskip = [\"nightly\"]\n"},
	} {
		if got, want := tomlPut(ownText, x.table, x.key, x.v), strings.Replace(ownText, x.old, x.new, 1); got != want {
			t.Errorf("%q %s:\n%s\nis not\n%s", x.table, x.key, got, want)
		}
	}
}

// settles has the fake keep the owner's settings, and says what is in them.
func (w *world) settles(text string) func() string {
	w.fake.Set(func() { w.fake.Own = text })
	return func() (now string) { w.fake.Set(func() { now = w.fake.Own }); return }
}

func TestTheOwnersSettingsAreSwitches(t *testing.T) {
	w := signedIn(t)
	w.connected()
	now := w.settles(ownText)
	var s Standard
	w.ask("GET", "standard", nil, &s)
	at := func(name string) HeldTo {
		for _, r := range s.Repos {
			if r.Name == name {
				return r
			}
		}
		t.Fatalf("no %s in %+v", name, s.Repos)
		return HeldTo{}
	}
	if s.Repo != "alex/standards" || s.Updates != "by itself" || strings.Join(s.Write, " ") != "sam" || !at("alex/harbor").Held || !at("alex/harbor").Nightly || at("alex/lantern").Nightly || at("alex/lantern").Skips[0] != "audit" {
		t.Errorf("%+v", s)
	}
	w.startedAt()
	if code, text := w.ask("PUT", "standard", M{"repo": "alex/harbor", "held": false}, &s); code != 200 || at("alex/harbor").Held || !at("alex/atlas").Held {
		t.Errorf("%d %s", code, text)
	}
	w.starts("a repository that is taken out", "alex/standards reconcile.yml repo=harbor")
	if !strings.Contains(now(), `leave_out = ["harbor"]`) || strings.Contains(now(), "atlas") {
		t.Error(now())
	}
	w.ask("PUT", "standard", M{"repo": "alex/harbor", "held": true}, &s)
	if strings.Contains(now(), "leave_out") || now() != ownText {
		t.Error(now())
	}
	// Everybody can read the file: a private one stands there by its number, and is known by it again.
	w.fake.Set(func() { w.fake.Secret = "harbor" })
	w.s.watch.state.mu.Lock()
	w.s.watch.state.Repos["alex/harbor"].Private = true
	w.s.watch.state.mu.Unlock()
	w.ask("PUT", "standard", M{"repo": "alex/harbor", "held": false}, &s)
	if !strings.Contains(now(), `leave_out = ["id:77"]`) || strings.Contains(now(), "harbor") || at("alex/harbor").Held {
		t.Error(now(), at("alex/harbor"))
	}
	w.settles(strings.Replace(ownText, "\n\n", "\nrepositories = [\"id:77\"]\n\n", 1))
	if w.ask("GET", "standard", nil, &s); !at("alex/harbor").Held || at("alex/atlas").Held {
		t.Errorf("%+v", s.Repos)
	}
	w.settles(ownText)
	w.ask("PUT", "standard", M{"repo": "alex/lantern", "nightly": true}, &s)
	if !strings.Contains(now(), "skip = [\"audit\"]") || !at("alex/lantern").Nightly {
		t.Error(now())
	}
	w.must(200, "PUT", "standard", M{"updates": "when I say so"}, `"when I say so"`)
	w.must(400, "PUT", "standard", M{"updates": "never"}, "")
	w.must(400, "PUT", "standard", M{"may_write": []string{"sam; rm"}}, "is no name")
	w.must(400, "PUT", "standard", M{"repo": "alex/nothing", "held": true}, "")
	w.startedAt()
	w.must(200, "POST", "standard/take", M{}, "")
	w.starts("taking a version", "alex/standards update.yml now=true")
	w.settles("")
	w.must(404, "GET", "standard", nil, "nobody's settings")
}

func TestAPowerfulAppIsAskedForLittle(t *testing.T) {
	got := less(map[string]string{"administration": "write", "secrets": "write", "contents": "write", "checks": "read", "metadata": "read"}).(map[string]any)["permissions"].(map[string]string)
	if len(got) != 3 || got["contents"] != "write" || got["checks"] != "read" {
		t.Errorf("%v", got)
	}
	if less(nil) != nil {
		t.Error("where nothing is known, GitHub decides")
	}
}

func TestATerminalGivesTheDashboardItsApp(t *testing.T) {
	w := signedIn(t)
	word := strings.Repeat("w", 40)
	send := func(what string, body any) (int, map[string]string) {
		raw, _ := json.Marshal(body)
		res, err := http.Post(w.web.URL+"/hooks/setup/"+what, "application/json", strings.NewReader(string(raw)))
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		said := map[string]string{}
		_ = json.NewDecoder(res.Body).Decode(&said)
		return res.StatusCode, said
	}
	w.connected()
	v, _ := w.s.store.Settings()
	key := v.App.Key
	w.fake.Set(func() { w.fake.Permissions = M{"contents": "write", "issues": "write", "pull_requests": "write"} })
	give := M{"word": word, "id": 77, "key": key}
	if code, _ := send("give", give); code != 410 {
		t.Errorf("nobody asked, and it was answered %d", code)
	}
	if code, _ := send("ask", M{"word": "short"}); code != 400 {
		t.Errorf("a short word: %d", code)
	}
	code, said := send("ask", M{"word": word, "app": "standards of alex", "from": "mac"})
	if code != 200 || len(said["code"]) != 9 {
		t.Fatalf("%d %v", code, said)
	}
	if code, _ := send("give", give); code != 202 {
		t.Errorf("before a yes: %d", code)
	}
	w.must(404, "GET", "github/given/XXXX-XXXX", nil, "Nobody asks")
	w.must(200, "GET", "github/given/"+said["code"], nil, `"now":"dash"`)
	// A token of an app can say no yes: only somebody at a page.
	res, _ := http.Post(w.web.URL+"/api/v1/github/given/"+said["code"], "application/json", strings.NewReader(`{"yes":true}`))
	if res.StatusCode != 401 {
		t.Errorf("whoever is not signed in: %d", res.StatusCode)
	}
	w.must(200, "POST", "github/given/"+said["code"], M{"yes": false}, `"said":"no"`)
	if code, _ := send("give", give); code != 403 {
		t.Errorf("after a no: %d", code)
	}
	_, said = send("ask", M{"word": word, "app": "standards of alex", "from": "mac"})
	w.must(200, "POST", "github/given/"+said["code"], M{"yes": true}, `"said":"yes"`)
	if code, _ := send("give", M{"word": strings.Repeat("x", 40), "id": 77, "key": key}); code != 410 {
		t.Errorf("another terminal: %d", code)
	}
	if code, _ := send("give", give); code != 200 {
		t.Errorf("after a yes: %d", code)
	}
	if v, _ := w.s.store.Settings(); v.App.ID != 77 {
		t.Errorf("it has %+v", v.App.ID)
	}
	if code, _ := send("give", give); code != 410 {
		t.Errorf("a second time: %d", code)
	}
}
