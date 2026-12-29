package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"time"
)

// Whoever reaches only GitHub asks over GitHub (ci/standards_ci/post.py): a question is a commit on a branch
// `asks/<id>` of the owner's private repository `standards-line`, and the answer one on `answers/<id>`. It opens
// nothing: a question is put to the addresses a machine and a session use anyway, with the same proofs, and whoever
// cannot push there cannot ask.

const (
	postRepo = "standards-line"
	postMost = 20 << 20
	postKept = 2 * time.Hour // since the last word of a session
	postAsks = "refs/heads/asks/"
	postSaid = "answers/"
)

var postID = regexp.MustCompile(`^[0-9a-f]{16}$`)

// postAt is the repository the questions come over, or nothing: where the standards repository's owner has none, or
// where it is not private.
func (s *Server) postAt() string {
	whose := s.watch.whose()
	if whose == "" {
		return ""
	}
	return whose[:strings.Index(whose, "/")+1] + postRepo
}

// posts is whether there is one, "private", or "public", which is not used.
func (s *Server) posts() string {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	return s.watch.state.Post
}

// posted is a push GitHub tells of; it says whether it was a question.
func (s *Server) posted(body []byte) bool {
	var p struct {
		Ref     string `json:"ref"`
		After   string `json:"after"`
		Deleted bool   `json:"deleted"`
		Repo    struct {
			Name    string `json:"full_name"`
			Private bool   `json:"private"`
		} `json:"repository"`
	}
	if json.Unmarshal(body, &p) != nil || p.Repo.Name == "" || p.Repo.Name != s.postAt() {
		return false
	}
	id := strings.TrimPrefix(p.Ref, postAsks)
	if p.Deleted || !p.Repo.Private || id == p.Ref || !postID.MatchString(id) {
		return true // (nothing else of that repository is of interest)
	}
	go func() {
		ctx, done := context.WithTimeout(context.Background(), 5*time.Minute)
		defer done()
		if err := s.answers(ctx, p.Repo.Name, id, p.After); err != nil {
			slog.Warn("a question over GitHub was not answered", "error", err)
		}
	}()
	return true
}

// put writes GitHub's git objects: a file, or what holds files.
func (s *Server) put(ctx context.Context, repo, kind string, body any) (string, error) {
	var made struct {
		SHA string `json:"sha"`
	}
	err := s.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/git/"+kind, body, &made)
	return made.SHA, err
}

func (s *Server) answers(ctx context.Context, repo, id, commit string) error {
	raw, err := s.gh.Raw(ctx, "repos/"+repo+"/contents/ask.json?ref="+commit, 1<<16)
	if err != nil {
		return err
	}
	var ask struct {
		N      int    `json:"n"`
		Method string `json:"method"`
		Path   string `json:"path"`
		Secret string `json:"secret"`
	}
	if err := json.Unmarshal(raw, &ask); err != nil {
		return err
	}
	said := httptest.NewRecorder()
	switch path, _, _ := strings.Cut(ask.Path, "?"); {
	case path != "/hooks/machines" && !strings.HasPrefix(path, "/hooks/machines/") || strings.Contains(path, ".."):
		plain(said, 403, "only a machine is asked for over GitHub")
	default:
		body := []byte{}
		if ask.Method != http.MethodGet && ask.Method != http.MethodDelete {
			if body, err = s.gh.Raw(ctx, "repos/"+repo+"/contents/body?ref="+commit, postMost); missing(err) {
				body = nil
			} else if err != nil {
				return err
			}
		}
		req, err := http.NewRequestWithContext(ctx, ask.Method, "http://line"+ask.Path, bytes.NewReader(body))
		if err != nil {
			return err
		}
		req.Header.Set("Authorization", "Bearer "+ask.Secret)
		s.within().ServeHTTP(said, req)
	}
	files := []map[string]string{}
	about, _ := json.Marshal(map[string]int{"n": ask.N, "status": said.Code})
	for _, f := range []struct {
		name string
		data []byte
	}{{"answer.json", about}, {"body", said.Body.Bytes()}} {
		blob, err := s.put(ctx, repo, "blobs", map[string]string{"content": base64.StdEncoding.EncodeToString(f.data), "encoding": "base64"})
		if err != nil {
			return err
		}
		files = append(files, map[string]string{"path": f.name, "mode": "100644", "type": "blob", "sha": blob})
	}
	tree, err := s.put(ctx, repo, "trees", map[string]any{"tree": files})
	if err != nil {
		return err
	}
	made, err := s.put(ctx, repo, "commits", map[string]any{"message": "an answer", "tree": tree, "parents": []string{}})
	if err != nil {
		return err
	}
	if ask.N > 1 {
		if err := s.gh.Send(ctx, http.MethodPatch, "repos/"+repo+"/git/refs/heads/"+postSaid+id, map[string]any{"sha": made, "force": true}, nil); !missing(err) && !unmoved(err) {
			return err
		}
	}
	return s.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/git/refs", map[string]any{"ref": "refs/heads/" + postSaid + id, "sha": made}, nil)
}

// within is what can be asked over GitHub: the addresses of machines and sessions, which prove themselves.
func (s *Server) within() http.Handler {
	m := http.NewServeMux()
	s.lineRoutes(m)
	s.macRoutes(m)
	return m
}

// unmoved is GitHub's word for a branch that is not there, where it is to be moved.
func unmoved(err error) bool {
	r, is := err.(*Refusal)
	return is && r.Status == http.StatusUnprocessableEntity
}

// tidyPost takes the branches away of sessions nobody has heard of for a while.
func (s *Server) tidyPost(ctx context.Context, now time.Time) {
	repo := s.postAt()
	if repo == "" || s.posts() != "private" {
		return
	}
	var refs []struct {
		Name   string `json:"name"`
		Commit struct {
			SHA string `json:"sha"`
		} `json:"commit"`
	}
	if err := s.gh.Get(ctx, "repos/"+repo+"/branches?per_page=100", &refs); err != nil {
		return
	}
	for _, r := range refs {
		if !strings.HasPrefix(r.Name, "asks/") && !strings.HasPrefix(r.Name, postSaid) {
			continue
		}
		var c struct {
			Committer struct {
				Date time.Time `json:"date"`
			} `json:"committer"`
		}
		if s.gh.Get(ctx, "repos/"+repo+"/git/commits/"+r.Commit.SHA, &c) == nil && now.Sub(c.Committer.Date) > postKept {
			_ = s.gh.Send(ctx, http.MethodDelete, "repos/"+repo+"/git/refs/heads/"+r.Name, nil, nil)
		}
	}
}
