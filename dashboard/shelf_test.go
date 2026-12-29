package main

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

// The way of an app: built by the pipeline, signed by standards, fetched by an iPhone, opened there (shelf.go).

// appWord is GitHub's word for a run of the pipeline, in Harbor's repository unless something else is said.
func (w *world) appWord(change M) string {
	c := M{"iss": w.s.gh.api + "/_services/token", "aud": "standards-dashboard", "exp": time.Now().Add(time.Hour).Unix(), "repository": "alex/harbor", "repository_id": "801", "run_id": "5",
		"job_workflow_ref": "alex/standards/.github/workflows/standards.yml@refs/tags/v2"}
	for k, v := range change {
		c[k] = v
	}
	return fakegithub.Sign(c)
}

func (w *world) signer() string { return fakegithub.SignsApps(w.s.gh.api) }

// brings is a request of a run's; it answers what was said.
func (w *world) brings(what, word string, about M, body []byte, status int) string {
	w.t.Helper()
	method := "POST"
	if body == nil {
		method = "GET"
	}
	req, _ := http.NewRequest(method, w.web.URL+"/hooks/apps/ci/"+what, bytes.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+word)
	if about != nil {
		req.Header.Set("X-About", base64.StdEncoding.EncodeToString(must(json.Marshal(about))))
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	defer res.Body.Close()
	said, _ := io.ReadAll(res.Body)
	if res.StatusCode != status {
		w.t.Fatalf("%s was answered %d, not %d: %s", what, res.StatusCode, status, said)
	}
	return string(said)
}

func (w *world) told(says M) {
	w.t.Helper()
	w.brings("told", w.signer(), nil, must(json.Marshal(says)), 200)
}

// plain asks for something nobody has to sign in for.
func (w *world) plain(method, path string, header M, body string) (*http.Response, string) {
	w.t.Helper()
	req, _ := http.NewRequest(method, w.web.URL+strings.TrimPrefix(path, w.s.address), strings.NewReader(body))
	for k, v := range header {
		req.Header.Set(k, fmt.Sprint(v))
	}
	c := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := c.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	defer res.Body.Close()
	said, _ := io.ReadAll(res.Body)
	return res, string(said)
}

const anAnswer = "\x30\x82signed by the iPhone<dict><key>PRODUCT</key><string>iPhone18,1</string><key>UDID</key><string>00008150-00FA0E0000000002</string>\n<key>VERSION</key>  <string>24C101</string></dict>\x00"

// adds has the browser that asks add an iPhone.
func (w *world) addsPhone() {
	w.t.Helper()
	var i PhoneInvite
	w.ask("POST", "iphones", nil, &i)
	res, profile := w.plain("GET", i.Profile, nil, "")
	if res.Header.Get("Content-Type") != "application/x-apple-aspen-config" || !strings.Contains(profile, "<string>"+i.Profile+"</string>") || !strings.Contains(profile, "com.example.ci.add") {
		w.t.Fatalf("the profile: %v %s", res.Header, profile)
	}
	if res, _ := w.plain("POST", i.Profile, nil, "<key>UDID</key><string>x</string>"); res.StatusCode != 400 {
		w.t.Errorf("no iPhone was answered %d", res.StatusCode)
	}
	res, said := w.plain("POST", i.Profile, nil, anAnswer)
	if res.StatusCode != 301 || res.Header.Get("Location") != "https://ci.example.com/hooks/apps/added" {
		w.t.Fatalf("the iPhone's answer: %d %s", res.StatusCode, said)
	}
	if res, _ := w.plain("POST", i.Profile, nil, anAnswer); res.StatusCode != 404 {
		w.t.Error("an invitation is good twice")
	}
}

func TestAnAppGoesOntoAnIPhone(t *testing.T) {
	w := signedIn(t)
	w.fake.Set(func() { w.fake.Calls = nil })
	w.addsPhone()
	p := w.phones()
	if len(p.Phones) != 2 || p.This != p.Phones[1].ID || p.Phones[1].Name != "iPhone 17 Pro" || p.Phones[1].State != "new" {
		t.Fatalf("%+v", p)
	}
	w.eventually("the signing is started", func() bool { return w.fake.Did("POST repos/alex/standards/actions/workflows/iphone.yml/dispatches") })

	// The pipeline brings what it built.
	zip := bytes.Repeat([]byte("an app "), 100_000)
	about := M{"app": "harbor", "name": "Harbor", "commit": "abc", "notes": []M{}}
	if said := w.brings("built", w.appWord(M{"repository": "alex/atlas", "repository_id": "700"}), about, zip, 409); !strings.Contains(said, "harbor is alex/harbor's") {
		t.Error(said)
	}
	w.brings("built", w.appWord(nil), about, zip, 200)
	var work struct {
		Phones []M
		Apps   []struct {
			ID    string
			Built []struct{ Commit, File, SHA string }
		}
	}
	_ = json.Unmarshal([]byte(w.brings("work", w.signer(), nil, nil, 200)), &work)
	b := work.Apps[0].Built[len(work.Apps[0].Built)-1]
	if len(work.Phones) != 2 || work.Phones[1]["udid"] != "00008150-00FA0E0000000002" || b.Commit != "abc" {
		t.Fatalf("%+v", work)
	}
	if got := w.brings("file/"+b.File, w.signer(), nil, nil, 200); got != string(zip) {
		t.Error("another file than was brought")
	}

	// It is signed, and comes back.
	w.told(M{"making": M{"app": "harbor", "version": "1.4.0", "step": 7, "of": 26, "word": "signing"}, "phones": []M{{"id": p.This, "state": "ready"}}})
	if a := w.phones().of("alex/harbor"); a.Making == nil || a.Making.Step != 7 {
		t.Errorf("%+v", a)
	}
	if said := w.brings("number", w.signer(), nil, []byte(`{"app":"harbor"}`), 200); !strings.Contains(said, `"build":10`) {
		t.Error(said)
	}
	ipa := bytes.Repeat([]byte("signed "), 200_000)
	signed := M{"app": "harbor", "version": "1.4.0", "build": 10, "commit": "abc", "ends": "2099-12-01", "bundle": "com.example.harbor", "key": "FAKE-the-key-of-build-ten", "notes": []M{{"text": "New <things>", "pull": 43}}, "phones": []string{p.This}}
	if said := w.brings("signed", w.signer(), M{"app": "harbor", "version": "1.4.0", "sha": "other"}, ipa, 409); !strings.Contains(said, "arrived broken") {
		t.Error(said)
	}
	w.brings("signed", w.signer(), signed, ipa, 200)
	a := w.phones().of("alex/harbor")
	if a.Making != nil || a.Newest.Version != "1.4.0" || a.Newest.Size != int64(len(ipa)) || a.Here.State != "none" {
		t.Fatalf("%+v %+v", a, a.Here)
	}
	if _, err := os.Stat(filepath.Join(w.s.store.dir, "apps", b.File)); err == nil {
		t.Error("what was built is kept after it was signed")
	}

	// The iPhone fetches it.
	var l AppLink
	w.ask("POST", "iphone/harbor/install", nil, &l)
	u, _ := url.Parse(l.Link)
	if u.Scheme != "itms-services" || u.Query().Get("action") != "download-manifest" {
		t.Fatal(l.Link)
	}
	if a = w.phones().of("alex/harbor"); a.Here.State != "asked" {
		t.Errorf("%+v", a.Here)
	}
	res, plist := w.plain("GET", u.Query().Get("url"), nil, "")
	if res.Header.Get("Content-Type") != "text/xml; charset=utf-8" || !strings.Contains(plist, "<string>com.example.harbor</string>") || !strings.Contains(plist, "<string>1.4.0</string>") {
		t.Fatal(plist)
	}
	at := regexp.MustCompile(`<string>([^<\s]+/app\.ipa)</string>`).FindStringSubmatch(plist)[1]
	if res, _ := w.plain("HEAD", at, nil, ""); res.ContentLength != int64(len(ipa)) {
		t.Errorf("its size: %d", res.ContentLength)
	}
	if a = w.phones().of("alex/harbor"); a.Here.State != "asked" {
		t.Errorf("looking at its size is no fetching: %+v", a.Here)
	}
	res, first := w.plain("GET", at, M{"Range": "bytes=0-699999"}, "")
	if res.StatusCode != 206 || first != string(ipa[:700_000]) {
		t.Errorf("a part of it: %d", res.StatusCode)
	}
	if a = w.phones().of("alex/harbor"); a.Here.State != "sending" || a.Here.Share != 0.5 {
		t.Errorf("%+v", a.Here)
	}
	if _, rest := w.plain("GET", at, M{"Range": "bytes=700000-"}, ""); rest != string(ipa[700_000:]) {
		t.Error("the rest of it")
	}
	if a = w.phones().of("alex/harbor"); a.Here.State != "finishing" {
		t.Errorf("%+v", a.Here)
	}
	if res, _ := w.plain("GET", strings.Replace(at, "app.ipa", "icon.png", 1), nil, ""); res.Header.Get("Content-Type") != "image/png" {
		t.Error("no icon")
	}

	// The app opens there, and says so.
	opens := func(key string, says M) (int, string) {
		res, said := w.plain("POST", "/hooks/apps/u/harbor", M{"Authorization": "Bearer " + key}, string(must(json.Marshal(says))))
		return res.StatusCode, said
	}
	if code, _ := opens("FAKE-another-key-than-that", M{"build": 10}); code != 404 {
		t.Errorf("another key was answered %d", code)
	}
	code, said := opens("FAKE-the-key-of-build-ten", M{"build": 10, "version": "1.4.0", "phone": "vendor-1", "model": "iPhone18,1"})
	if code != 200 || !strings.Contains(said, `"page":"https://ci.example.com/apps/harbor"`) || !strings.Contains(said, `New \u003cthings\u003e`) {
		t.Errorf("%d %s", code, said)
	}
	a = w.phones().of("alex/harbor")
	if a.Here.State != "has" || a.Here.Version != "1.4.0" || a.Here.Ends != "2099-12-01" || a.Here.Newer || len(a.Installed) != 2 {
		t.Errorf("%+v %+v", a.Here, a.Installed)
	}

	// The same iPhone asks from the app itself for the next one.
	signed["build"], signed["version"], signed["key"] = 11, "1.5.0", "FAKE-the-key-of-build-eleven"
	w.brings("signed", w.signer(), signed, ipa, 200)
	if _, said = opens("FAKE-the-key-of-build-ten", M{"build": 10, "version": "1.4.0", "phone": "vendor-1", "model": "iPhone18,1", "install": true}); !strings.Contains(said, `"version":"1.5.0"`) || !strings.Contains(said, "itms-services://") {
		t.Error(said)
	}
	if a = w.phones().of("alex/harbor"); a.Here.State != "asked" || !a.Here.Newer {
		t.Errorf("%+v", a.Here)
	}

	// It is all there after a restart, and a link does not live for ever.
	w.replaced()
	if a = w.phones().of("alex/harbor"); a.Newest.Version != "1.5.0" || len(a.Installed) != 2 {
		t.Errorf("%+v", a)
	}
	_ = w.s.shelves(func(h *shelf) error {
		for _, l := range h.Links {
			l.Made = l.Made.Add(-11 * time.Minute)
		}
		return nil
	})
	if res, _ := w.plain("GET", at, nil, ""); res.StatusCode != 404 {
		t.Errorf("a link that has ended was answered %d", res.StatusCode)
	}
	if a = w.phones().of("alex/harbor"); a.Here.State != "stuck" {
		t.Errorf("%+v", a.Here)
	}

	// The iPhone goes off the list.
	w.must(200, "PUT", "iphones/"+p.This, M{"name": "Alex's iPhone"}, "Alex's iPhone")
	w.must(200, "DELETE", "iphones/"+p.This, nil, "")
	if p = w.phones(); len(p.Phones) != 1 || p.This != "" || p.of("alex/harbor").Here != nil {
		t.Errorf("%+v", p)
	}
	w.must(200, "PUT", "iphones/phone-1", M{"this": true}, `"this":"phone-1"`)
	w.must(404, "PUT", "iphones/none", M{"this": true}, "")
}

func TestAPullRequestIsTriedBesideTheApp(t *testing.T) {
	w := signedIn(t)
	w.must(200, "PUT", "iphones/phone-1", M{"this": true}, "")
	w.brings("built", w.appWord(nil), M{"app": "harbor", "name": "Harbor", "commit": "first", "pull": 50, "title": "Slower lamps"}, []byte("zip"), 200)
	w.must(200, "POST", "iphone/harbor/try", M{"pull": 50}, `"state":"waiting"`)
	w.brings("signed", w.signer(), M{"app": "harbor", "pull": 50, "build": 10, "commit": "first", "ends": "2099-01-01", "bundle": "com.example.harbor.preview", "key": "FAKE-the-key-of-a-preview"}, []byte("ipa"), 200)
	w.told(M{"unwanted": M{"app": "harbor", "what": M{"pull": 50}}})
	is := func(state string, ready bool) {
		t.Helper()
		if p := w.phones().of("alex/harbor").Previews[0]; p.Pull != 50 || p.Title != "Slower lamps" || p.Ready != ready || p.Here.State != state {
			t.Errorf("%+v %+v", p, p.Here)
		}
	}
	is("none", true)
	if raw := w.brings("work", w.signer(), nil, nil, 200); !strings.Contains(raw, `"wanted":[]`) {
		t.Error(raw)
	}
	var l AppLink
	w.ask("POST", "iphone/harbor/install", M{"pull": 50}, &l)
	u, _ := url.Parse(l.Link)
	if _, plist := w.plain("GET", u.Query().Get("url"), nil, ""); !strings.Contains(plist, "<string>Harbor #50</string>") || !strings.Contains(plist, "<string>0.0.0</string>") {
		t.Error(plist)
	}
	_, _ = w.plain("POST", "/hooks/apps/u/harbor", M{"Authorization": "Bearer FAKE-the-key-of-a-preview"}, `{"build":10,"version":"0.0.0","phone":"vendor-9","model":"iPhone19,2"}`)
	is("has", true)
	// Another commit of it is not signed until somebody asks again.
	w.brings("built", w.appWord(nil), M{"app": "harbor", "name": "Harbor", "commit": "second", "pull": 50, "title": "Slower lamps"}, []byte("zip"), 200)
	is("has", false)
	// It is merged, and gone a day later.
	w.told(M{"pull": M{"app": "harbor", "pull": 50, "state": "merged", "version": "1.4.0"}})
	if all := w.phones().of("alex/harbor").Previews; len(all) != 1 || all[0].Pull != 41 {
		t.Errorf("%+v", all)
	}
	files := func() int { all, _ := os.ReadDir(filepath.Join(w.s.store.dir, "apps")); return len(all) }
	if files() != 2 {
		t.Errorf("%d files", files())
	}
	w.s.tidyApps(time.Now().Add(25 * time.Hour))
	if files() != 0 {
		t.Errorf("%d files a day later", files())
	}
}

func TestOnlyRunsOfStandardsBringApps(t *testing.T) {
	w := signedIn(t)
	about := M{"app": "harbor", "name": "Harbor", "commit": "abc"}
	for name, word := range map[string]string{
		"nobody": "", "not a word": "a.b.c", "another issuer": w.appWord(M{"iss": "https://evil.example.com"}), "for somebody else": w.appWord(M{"aud": "x"}), "one that has ended": w.appWord(M{"exp": 1}),
		"another workflow": w.appWord(M{"job_workflow_ref": "alex/harbor/.github/workflows/ci.yml@refs/heads/main"}), "somebody else's standards": w.appWord(M{"job_workflow_ref": "mallory/standards/.github/workflows/standards.yml@refs/tags/v2"}),
		"a repository nobody watches": w.appWord(M{"repository": "mallory/harbor"}), "signing on a branch": w.appWord(M{"repository": "alex/standards", "job_workflow_ref": "alex/standards/.github/workflows/iphone.yml@refs/heads/x"}),
	} {
		t.Log(name)
		w.brings("built", word, about, []byte("zip"), 403)
	}
	// The pipeline runs a repository's own code: it brings what it built, and nothing more.
	for _, what := range []string{"told", "number", "signed"} {
		w.brings(what, w.appWord(nil), about, []byte("{}"), 403)
	}
	w.brings("work", w.appWord(nil), nil, nil, 403)
	w.brings("file/FAKE-harbor-1.3.0", w.appWord(nil), nil, nil, 403)
	for _, id := range []string{"../../settings", "Harbor", "phones", ""} {
		w.brings("built", w.appWord(nil), M{"app": id, "commit": "abc"}, []byte("zip"), 400)
	}
	w.brings("file/..%2f..%2fsettings.json", w.signer(), nil, nil, 404)
	w.brings("icon/harbor", w.appWord(nil), nil, []byte("<svg>"), 400)
	was := w.phones().of("alex/lantern").Icon
	w.brings("icon/lantern", w.appWord(nil), nil, fakegithub.Icon(1), 200)
	if w.phones().of("alex/lantern").Icon != was {
		t.Error("a repository changed another one's icon")
	}
	// None of it is said to a stranger, or in the API.
	for _, path := range []string{"iphone", "iphones"} {
		if code, _ := w.another().ask("GET", path, nil, nil); code == 200 {
			t.Error(path)
		}
	}
	_, all := w.ask("GET", "iphone", nil, nil)
	for _, secret := range []string{"FAKE-harbor", "00008150", "udid", fingerprint(fakegithub.AppKey("harbor"))} {
		if strings.Contains(all, secret) {
			t.Errorf("the API says %s", secret)
		}
	}
	w.must(409, "POST", "iphone/harbor/install", M{"pull": 41}, "nothing signed to install")
	w.must(404, "POST", "iphone/none/install", nil, "")
}

func TestAnAppIsSentToTheIPhone(t *testing.T) {
	w := signedIn(t)
	w.must(409, "POST", "iphone/lantern/send", nil, "Open ci.example.com/apps/lantern on it instead.")
}

func TestOldVersionsGo(t *testing.T) {
	w := signedIn(t)
	sign := func(n int) {
		w.brings("signed", w.signer(), M{"app": "lantern", "version": fmt.Sprintf("2.%d.0", n), "build": 20 + n, "commit": fmt.Sprint(n), "ends": "2099-01-01", "bundle": "x", "key": fmt.Sprintf("FAKE-the-key-of-lantern-%d", n)}, []byte("ipa"), 200)
	}
	for n := range 12 {
		sign(n)
	}
	a := w.phones().of("alex/lantern")
	if a.Newest.Version != "2.11.0" || len(a.Earlier) != 10 || a.Earlier[9].Version != "1.5.0" { // (an iPhone still has 1.5.0)
		t.Errorf("%s, %+v", a.Newest.Version, a.Earlier)
	}
}
