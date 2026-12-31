package main

import (
	"strings"
	"testing"
)

// The command's side of sharing (desk.go), with an API token.
func TestAppsAreSharedFromTheCommand(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	key := w.letIn().token
	says := func(want int, do string, with M, texts ...string) string {
		t.Helper()
		code, text := w.line("POST", aDesk, key, M{"repository": "alex/recipes", "do": do, "with": with}, nil)
		if code != want {
			t.Errorf("%s %v: %d %s", do, with, code, text)
		}
		for _, x := range texts {
			if !strings.Contains(text, x) {
				t.Errorf("%s %v does not say %q:\n%s", do, with, x, text)
			}
		}
		return text
	}
	for _, do := range []string{"people", "share", "link", "unshare"} {
		if code, text := w.does(w.mayWrite("alex/harbor"), do, M{"name": "Sam", "apps": []string{"harbor"}}); code != 403 || !strings.Contains(text, "STANDARDS_TOKEN") {
			t.Errorf("%s by whoever may only write to a repository: %d %s", do, code, text)
		}
	}
	says(200, "people", nil, "Nothing is shared with anybody.", "of 100 iPhones this year")
	says(409, "share", M{"name": "Sam", "apps": []string{"nothing"}}, "there is no app nothing")
	says(409, "share", M{"apps": []string{"harbor"}}, "which name")
	says(200, "share", M{"name": "Sam", "apps": []string{"Harbor"}}, "https://ci.example.com/get/", "Sam can take Harbor. Works on one iPhone, the first to open it.")
	link := w.s.phones().People[0].Link
	says(200, "link", M{"name": "sam"}, link)
	says(200, "people", nil, "Sam  has not opened the link, which ends on ", link, "Harbor")
	w.guest(link).adds(samsPhone, "iPhone18,3")
	says(200, "people", nil, "Apple is checking the iPhone 17", "Harbor (is being signed)")
	says(409, "unshare", M{"name": "Sam", "apps": []string{"nothing"}}, "there is no app nothing")
	says(200, "unshare", M{"name": "Sam"}, "Harbor closes when Sam next opens it online.")
	says(409, "unshare", M{"name": "Sam"}, "nothing is shared with Sam")
	w.must(200, "GET", "audit", nil, `"action":"share","target":"Sam: Harbor"`)
}

// The same from a chat: by name at the apps, or with the link of the person's page, or the one that was given to them.
func TestAppsAreSharedFromAChat(t *testing.T) {
	c := connected(t, AgentMay{Daily: true, Lasting: true})
	c.shelf(nil)
	c.refuses("standards_do", M{"link": "/apps", "do": "share", "with": M{"name": "Sam", "apps": []string{"harbor"}}}, "is for standards_do_lasting")
	c.says("standards_do_lasting", M{"link": "/apps", "do": "share", "with": M{"name": "Sam", "apps": []string{"harbor"}, "note": "Tell me what you think"}}, "Done: share", "/get/")
	p := c.s.phones().People[0]
	c.says("standards_open", M{"link": "/apps"}, "Shared with other people", "Sam", p.Link, "unshare")
	for _, link := range []string{"/apps/people/" + p.ID, p.Link} {
		if text := c.says("standards_open", M{"link": link}, "Shared with Sam", "Tell me what you think", "- unshare"); strings.Contains(text, "- allow") {
			t.Errorf("nothing waits to be allowed:\n%s", text)
		}
	}
	c.refuses("standards_open", M{"link": "/apps/people/nobody"}, "othing is shared with this person")
	c.refuses("standards_do_lasting", M{"link": "/apps/people/" + p.ID, "do": "allow", "with": M{"on": true}}, "No new iPhone waits")
	c.says("standards_do_lasting", M{"link": "/apps/people/" + p.ID, "do": "unshare"}, "Done: unshare")
	if left := c.s.phones().People; len(left) != 0 {
		t.Errorf("still shared: %+v", left)
	}
	if text, no := (connected(t, AgentMay{Daily: true})).uses("standards_do_lasting", M{"link": "/apps", "do": "share", "with": M{"name": "Sam", "apps": []string{"harbor"}}}); !no {
		t.Errorf("one that may do nothing lasting shares: %s", text)
	}
}
