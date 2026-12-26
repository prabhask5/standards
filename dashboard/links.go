package main

import (
	"errors"
	"html"
	"net/http"
	"net/url"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

// What people and programs write on GitHub links to GitHub. Where the dashboard has a page for the same thing,
// what is read here leads to that page. Only the program knows which those are: the page would have to guess,
// and a guess ends at a page that says there is nothing. What is on GitHub itself is never changed.

var (
	// A link's tag and the text right behind it. GitHub writes every attribute in double quotes, and escapes
	// what looks like a tag in somebody's text.
	anchor     = regexp.MustCompile(`(<a\s[^>"]*(?:"[^"]*"[^>"]*)*>)([^<]*)`)
	image      = regexp.MustCompile(`<img\s[^>"]*(?:"[^"]*"[^>"]*)*>`)
	picture    = regexp.MustCompile(`^/([\w.-]+/[\w.-]+)/(?:blob|raw)/([0-9a-f]{40})/(.+)$`)
	attribute  = regexp.MustCompile(`\s([\w-]+)="([^"]*)"`)
	fullCommit = regexp.MustCompile(`^[0-9a-f]{40}$`)
	mention    = regexp.MustCompile(`(?:^|[^\w/&#-])#(\d+)\b`) // not owner/name#7, which is another repository's
	squashed   = regexp.MustCompile(`\(#(\d+)\)$`)             // how GitHub ends the title of a commit it made of a pull request
)

// ours is GitHub's HTML with the links the dashboard has a page for leading there. `github` is any address of
// the GitHub it came from.
func (s *Server) ours(github, text string) string {
	from, err := url.Parse(github)
	if err != nil {
		return text
	}
	text = image.ReplaceAllStringFunc(text, func(tag string) string { return s.reachable(from, tag) })
	return anchor.ReplaceAllStringFunc(text, func(link string) string {
		m := anchor.FindStringSubmatch(link)
		tag, says := m[1], m[2]
		for _, at := range attribute.FindAllStringSubmatchIndex(tag, -1) {
			if tag[at[2]:at[3]] != "href" {
				continue
			}
			had := tag[at[4]:at[5]]
			to, err := url.Parse(html.UnescapeString(had))
			if err != nil || to.Host == "" || host(to) != host(from) {
				return link
			}
			page := s.watch.page(to)
			if page == "" {
				return link
			}
			if says == had { // an address somebody pasted is its own text
				says = s.address + page
			}
			return tag[:at[4]] + s.address + page + tag[at[5]:] + says
		}
		return link
	})
}

// reachable is a picture's tag with an address its reader can load. One that lies in a private repository is
// shown only to a browser that GitHub knows, and to it only on GitHub's own pages: the dashboard fetches it.
func (s *Server) reachable(from *url.URL, tag string) string {
	for _, at := range attribute.FindAllStringSubmatchIndex(tag, -1) {
		if tag[at[2]:at[3]] != "src" {
			continue
		}
		to, err := url.Parse(html.UnescapeString(tag[at[4]:at[5]]))
		if err != nil || host(to) != host(from) {
			return tag
		}
		m := picture.FindStringSubmatch(to.EscapedPath())
		if m == nil {
			return tag
		}
		if repo, err := s.known(m[1]); err != nil || !repo.Private {
			return tag
		}
		return tag[:at[4]] + s.address + "/api/v1/pictures/" + m[1] + "/" + m[2] + "/" + m[3] + tag[at[5]:]
	}
	return tag
}

// What a picture may be: nothing that can hold a script.
var pictureTypes = map[string]string{".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}

// picture answers with one of a repository's, as it is at a commit.
func (s *Server) picture(w http.ResponseWriter, r *http.Request) {
	if !s.signedIn(r) {
		fail(w, say{401, "sign in first"})
		return
	}
	repo, err := s.known(repoOf(r))
	kind, commit := pictureTypes[strings.ToLower(path.Ext(r.PathValue("path")))], r.PathValue("commit")
	if name := "/" + r.PathValue("path"); err != nil || kind == "" || !fullCommit.MatchString(commit) || path.Clean(name) != name {
		fail(w, errNotThere)
		return
	}
	file := (&url.URL{Path: r.PathValue("path")}).EscapedPath()
	data, err := s.gh.Raw(r.Context(), "repos/"+repo.Name+"/contents/"+file+"?ref="+commit, 10<<20)
	if err != nil {
		if no := (*Refusal)(nil); errors.As(err, &no) && no.Status == 404 {
			err = errNotThere
		}
		fail(w, err)
		return
	}
	w.Header().Set("Content-Type", kind)
	w.Header().Set("Cache-Control", "private, max-age=604800, immutable") // a commit's file is never another one
	_, _ = w.Write(data)
}

func host(u *url.URL) string { return strings.TrimPrefix(strings.ToLower(u.Host), "www.") }

// page is where the dashboard shows what an address of GitHub shows, or nothing. An address of a place within
// a page (one comment, a line of a log, a pull request's files, an earlier attempt) stays GitHub's: the
// dashboard has no address for those, and its page would only be near it.
func (w *Watcher) page(to *url.URL) string {
	asks := to.Query()
	asks.Del("pr") // GitHub's own links to a run say which pull request they were pressed on
	parts := strings.Split(strings.Trim(to.Path, "/"), "/")
	if to.Fragment != "" || len(asks) > 0 || len(parts) < 2 {
		return ""
	}
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	repo := parts[0] + "/" + parts[1]
	if w.state.Repos[repo] == nil { // GitHub does not mind capitals
		for name := range w.state.Repos {
			if strings.EqualFold(name, repo) {
				repo = name
			}
		}
		if w.state.Repos[repo] == nil {
			return ""
		}
	}
	rest := parts[2:]
	switch {
	case len(rest) == 0:
		return "/repos/" + repo
	case len(rest) == 2 && (rest[0] == "pull" || rest[0] == "issues"): // GitHub takes either for a pull request
		if n, err := strconv.Atoi(rest[1]); err == nil && w.state.has(repo, n) {
			return "/pulls/" + repo + "/" + strconv.Itoa(n)
		}
	case (len(rest) == 3 || len(rest) == 5 && rest[3] == "job") && rest[0] == "actions" && rest[1] == "runs":
		// A job is on its run's page, but where the run was started again it may be one of an attempt before,
		// which is not shown; its address does not say.
		id, err := strconv.ParseInt(rest[2], 10, 64)
		if err == nil && slices.ContainsFunc(w.state.Runs[repo], func(r Run) bool { return r.ID == id && (len(rest) == 3 || r.Attempt <= 1) }) {
			return "/runs/" + repo + "/" + itoa(id)
		}
	}
	return ""
}

// has says whether a pull request is one of those the dashboard shows. Call it with the state locked.
func (s *State) has(repo string, number int) bool {
	key := pullKey(repo, number)
	return s.Pulls[key] != nil || s.Past[key] != nil
}

// named is the pull requests a text of a repository names as #7, of those the dashboard shows.
func (w *Watcher) named(repo, text string) []int {
	var out []int
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for _, m := range mention.FindAllStringSubmatch(text, -1) {
		if n, err := strconv.Atoi(m[1]); err == nil && w.state.has(repo, n) && !slices.Contains(out, n) {
			out = append(out, n)
		}
	}
	return out
}

// madeOf is the pull request a commit on the default branch was made of, or 0.
func (w *Watcher) madeOf(repo, title string) int {
	if at := squashed.FindString(title); at != "" {
		if all := w.named(repo, at); len(all) == 1 {
			return all[0]
		}
	}
	return 0
}
