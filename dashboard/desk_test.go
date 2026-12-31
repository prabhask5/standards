package main

import (
	"net/http"
	"strings"
	"testing"
)

// What a checkout may have done here (desk.go).

const aDesk = "/hooks/machines/0123456789abcdef01234567/do"

func (w *world) mayWrite(repo string) M {
	w.fake.Set(func() {
		w.fake.Refs = map[string]string{repo + "/refs/standards/machines/0123456789abcdef01234567-" + fingerprint("FAKE-secret"): "abc"}
	})
	return M{"repository": repo, "session": fingerprint("FAKE-secret")}
}

func (w *world) does(ask M, do string, with M) (int, string) {
	w.t.Helper()
	ask["do"], ask["with"] = do, with
	return w.line("POST", aDesk, "", ask, nil)
}

func TestACheckoutJoinsTheStandard(t *testing.T) {
	w := signedIn(t)
	w.fake.Set(func() { w.fake.Own = "repositories = [\"atlas\"]\n" })
	if code, text := w.does(M{"repository": "alex/harbor", "session": fingerprint("FAKE-secret")}, "join", nil); code != 403 || !strings.Contains(text, "has not shown") {
		t.Errorf("whoever shows nothing: %d %s", code, text)
	}
	if code, text := w.does(w.mayWrite("alex/harbor"), "join", nil); code != 200 || !strings.Contains(text, "alex/harbor is held to the standard from now on") {
		t.Fatalf("%d %s", code, text)
	}
	w.eventually("the name is gone from the repository", func() (gone bool) { w.fake.Set(func() { gone = len(w.fake.Refs) == 0 }); return gone })
	if !strings.Contains(w.fake.Own, `repositories = ["atlas", "harbor"]`) {
		t.Errorf("the list is %q", w.fake.Own)
	}
	w.must(200, "GET", "audit", nil, `"by":"standards, in a checkout of harbor"`)
	if code, text := w.does(w.mayWrite("alex/nobody"), "join", nil); code != 409 || !strings.Contains(text, "does not see alex/nobody") {
		t.Errorf("one that is not there: %d %s", code, text)
	}
	// Whoever may write to a repository may not merge by it, nor touch another's.
	for _, do := range []string{"merge", "release", "withdraw", "leave", "change", ""} {
		if code, _ := w.does(w.mayWrite("alex/harbor"), do, nil); code != 400 {
			t.Errorf("%q is done from a checkout: %d", do, code)
		}
	}
}

func TestACheckoutAsksAboutItsApp(t *testing.T) {
	w := signedIn(t)
	if code, text := w.does(w.mayWrite("alex/recipes"), "app", nil); code != 409 || !strings.Contains(text, "has no iPhone app here yet") {
		t.Errorf("%d %s", code, text)
	}
	app := ""
	for _, a := range w.s.phones().Apps {
		if a.Newest != nil {
			app = a.Repo
		}
	}
	if app == "" {
		t.Fatal("no app has a version")
	}
	if code, text := w.does(w.mayWrite(app), "app", nil); code != 200 || !strings.Contains(text, "version ") || strings.Contains(text, "standards_do") {
		t.Errorf("%d %s", code, text)
	}
	if code, text := w.does(w.mayWrite(app), "back", M{"version": "9.9.9"}); code != 409 {
		t.Errorf("a version that never was: %d %s", code, text)
	}
	// With a token nothing has to be shown.
	key := w.letIn().token
	if code, text := w.line("POST", aDesk, key, M{"repository": app, "do": "app"}, nil); code != 200 {
		t.Errorf("%d %s", code, text)
	}
	if code, _ := w.line("POST", aDesk, "st_made-up", M{"repository": app, "do": "app"}, nil); code != http.StatusBadRequest {
		t.Errorf("a token that is none: %d", code)
	}
}
