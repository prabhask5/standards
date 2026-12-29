package main

import (
	"encoding/json"
	"strings"
	"testing"

	"standards/dashboard/fakegithub"
)

// A question that comes as a commit (post.go).

func (w *world) commits(id string, n int, ask M, body string, private bool, repo string) {
	files := map[string]string{"ask.json": string(must(json.Marshal(ask)))}
	if body != "" {
		files["body"] = body
	}
	w.webhook("push", M{"ref": "refs/heads/asks/" + id, "after": w.fake.Push(files), "repository": M{"full_name": repo, "private": private}})
}

func TestAQuestionComesOverGitHub(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.aMac()
	line, secret := w.onMac("alex/atlas")
	const id, repo = "0123456789abcdef", "alex/standards-line"
	last := ""
	asks := func(n int, method, path, secret, body string) (status int, said string) {
		t.Helper()
		w.commits(id, n, M{"n": n, "method": method, "path": path, "secret": secret}, body, true, repo)
		w.eventually("it is answered", func() bool { sha, _ := w.fake.Branch(repo, "answers/"+id, ""); return sha != "" && sha != last })
		var about struct{ N, Status int }
		sha, text := w.fake.Branch(repo, "answers/"+id, "answer.json")
		last = sha
		if err := json.Unmarshal([]byte(text), &about); err != nil || about.N != n {
			t.Fatalf("%s: %v", text, err)
		}
		_, said = w.fake.Branch(repo, "answers/"+id, "body")
		return about.Status, said
	}
	at := "/hooks/machines/" + line
	if status, said := asks(1, "GET", at, secret, ""); status != 200 || !strings.Contains(said, `"stands"`) {
		t.Errorf("%d %s", status, said)
	}
	if status, said := asks(2, "POST", at+"/work", secret, `{"do":"mac","args":["pnpm","install"]}`); status != 200 || !strings.Contains(said, `"n":1`) {
		t.Errorf("%d %s", status, said)
	}
	// The same proofs as over the network, and no other address.
	if status, _ := asks(3, "GET", at, "another", ""); status == 200 {
		t.Error("another secret was let in")
	}
	for i, path := range []string{"/api/v1/home", "/hooks/github", "/hooks/machines/../github", "/hooks/mac/next", "/"} {
		if status, _ := asks(4+i, "GET", path, secret, ""); status != 403 {
			t.Errorf("%s was answered %d", path, status)
		}
	}
	// A repository of another name, or one that everybody can read, carries nothing.
	w.fake.Set(func() { w.fake.Calls = nil })
	w.commits(id, 20, M{"n": 20, "method": "GET", "path": at, "secret": secret}, "", false, repo)
	w.commits(id, 21, M{"n": 21, "method": "GET", "path": at, "secret": secret}, "", true, "alex/atlas")
	w.commits("not-an-id", 22, M{"n": 22, "method": "GET", "path": at, "secret": secret}, "", true, repo)
	w.s.watch.everything(t.Context())
	if w.fake.Did("POST repos/" + repo + "/git/blobs") {
		t.Error("one of them was answered")
	}
}

func TestTheRepositoryThatCarriesIsNoRepository(t *testing.T) {
	w := signedIn(t)
	is := func(want string) {
		t.Helper()
		w.s.watch.everything(t.Context())
		var all []Repo
		w.ask("GET", "repos", nil, &all)
		for _, r := range all {
			if strings.Contains(r.Name, postRepo) {
				t.Error("it is among the repositories")
			}
		}
		var room Room
		w.ask("GET", "machines", nil, &room)
		if room.Post != want {
			t.Errorf("%q, not %q", room.Post, want)
		}
	}
	is("")
	w.fake.Repository(fakegithub.M{"full_name": "alex/" + postRepo, "name": postRepo, "private": true, "default_branch": "main"})
	is("private")
}
