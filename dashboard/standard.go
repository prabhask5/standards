package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net/http"
	"regexp"
	"slices"
	"strings"
	"time"
)

// The owner's settings of standards itself: `standard.toml` in their own standards repository. `standards settings`
// asks for them in a terminal, and these are the same as switches. Each change is a commit there, and the reconciler
// looks at what it is about at once.

const settingsFile = "standard.toml"

// Standard is what every repository is held to, as far as its owner chooses.
type Standard struct {
	Repo     string    `json:"repo"`              // where it lies
	Version  string    `json:"version,omitempty"` // of the framework, where this is a copy of it
	Newer    string    `json:"newer,omitempty"`   // one that waits for a yes
	Updates  string    `json:"updates" one:"by itself,when I say so"`
	Write    []string  `json:"may_write"` // who may open, close and merge pull requests besides the owner
	Repos    []HeldTo  `json:"repos"`
	ReadOnly string    `json:"read_only,omitempty"` // why nothing can be changed here
	At       time.Time `json:"at,omitzero"`
}

// HeldTo is one repository, and what is otherwise there.
type HeldTo struct {
	Name    string   `json:"name"`
	Private bool     `json:"private"`
	Held    bool     `json:"held"`
	Nightly bool     `json:"nightly"`
	Skips   []string `json:"skips"` // the steps of the reconciler that are left out there, beside the night
}

// StandardDo changes one thing.
type StandardDo struct {
	Updates *string   `json:"updates,omitempty"`
	Write   *[]string `json:"may_write,omitempty"`
	Repo    string    `json:"repo,omitempty"` // owner/name, for the two below
	Held    *bool     `json:"held,omitempty"`
	Nightly *bool     `json:"nightly,omitempty"`
}

// ---- the file --------------------------------------------------------------------------------------

var tableHead = regexp.MustCompile(`^\s*\[([^\[\]]+)\]\s*(#.*)?$`)

// tomlAt finds a key: its first and its last line, and what it says as JSON; and where the table begins and ends.
// (It knows what this file has in it: words, yes and no, and lists of words.)
func tomlAt(lines []string, table, key string) (first, last int, value string, begins, ends int) {
	begins, ends, first = -1, len(lines), -1
	if table == "" {
		begins = 0
	}
	for i, l := range lines {
		m := tableHead.FindStringSubmatch(l)
		switch {
		case m == nil:
		case begins >= 0:
			ends = i
			i = len(lines)
		case tableName(m[1]) == table:
			begins = i + 1
		}
		if ends < len(lines) {
			break
		}
	}
	if begins < 0 {
		return -1, -1, "", -1, -1
	}
	for i := begins; i < ends; i++ {
		k, rest, ok := strings.Cut(lines[i], "=")
		if !ok || strings.Trim(strings.TrimSpace(k), `"`) != key || strings.HasPrefix(strings.TrimSpace(k), "#") {
			continue
		}
		for j := i; j < ends; j++ {
			if j > i {
				rest += "\n" + lines[j]
			}
			if v, ok := tomlValue(rest); ok {
				return i, j, v, begins, ends
			}
		}
	}
	return -1, -1, "", begins, ends
}

// atNight is the step that is the night.
func atNight(step string) bool { return step == "nightly" || step == "night" }

func tableName(s string) string {
	parts := regexp.MustCompile(`"(?:[^"\\]|\\.)*"|[A-Za-z0-9_-]+`).FindAllString(s, -1)
	for i, p := range parts {
		parts[i] = strings.Trim(p, `"`)
	}
	return strings.Join(parts, "\x00")
}

var (
	remark   = regexp.MustCompile(`("(?:[^"\\]|\\.)*")|#[^\n]*`)
	lastMark = regexp.MustCompile(`,\s*\]`)
)

// tomlValue is a value as JSON has it, and whether it is whole.
func tomlValue(s string) (string, bool) {
	s = strings.TrimSpace(lastMark.ReplaceAllString(remark.ReplaceAllString(s, "$1"), "]"))
	return s, json.Valid([]byte(s))
}

func tomlGet(text, table, key string, into any) bool {
	_, _, v, _, _ := tomlAt(strings.Split(text, "\n"), table, key)
	return v != "" && json.Unmarshal([]byte(v), into) == nil
}

func written(v any) string {
	if list, ok := v.([]string); ok {
		out := []string{}
		for _, x := range list {
			out = append(out, written(x))
		}
		return "[" + strings.Join(out, ", ") + "]"
	}
	data, _ := json.Marshal(v)
	return string(data)
}

// tomlPut is the text with a key at a value, and every other line as it was. Nothing (nil) takes the key out.
func tomlPut(text, table, key string, v any) string {
	lines := strings.Split(strings.TrimRight(text, "\n"), "\n")
	first, last, _, begins, ends := tomlAt(lines, table, key)
	quotedKey := func(k string) string {
		if regexp.MustCompile(`^[A-Za-z0-9_-]+$`).MatchString(k) {
			return k
		}
		return written(k)
	}
	switch {
	case first >= 0 && v == nil:
		lines = slices.Delete(lines, first, last+1)
		if table != "" && (begins == len(lines) || strings.TrimSpace(lines[begins]) == "") { // a table with nothing in it
			lines = slices.Delete(lines, begins-1, begins)
		}
	case first >= 0:
		lines = slices.Replace(lines, first, last+1, quotedKey(key)+" = "+written(v))
	case v == nil:
	case begins < 0:
		parts := strings.Split(table, "\x00")
		for i, p := range parts {
			parts[i] = quotedKey(p)
		}
		lines = append(lines, "", "["+strings.Join(parts, ".")+"]", quotedKey(key)+" = "+written(v))
	default:
		at := ends
		for at > begins && (strings.TrimSpace(lines[at-1]) == "" || ends < len(lines) && strings.HasPrefix(strings.TrimSpace(lines[at-1]), "#")) {
			at-- // what stands right above the next table is that one's
		}
		lines = slices.Insert(lines, at, quotedKey(key)+" = "+written(v))
	}
	return regexp.MustCompile(`\n{3,}`).ReplaceAllString(strings.TrimRight(strings.Join(lines, "\n"), "\n"), "\n\n") + "\n"
}

// ---- what the page shows, and does -----------------------------------------------------------------

func (s *Server) ownSettings(ctx context.Context) (repo, text, sha string, err error) {
	if repo = s.watch.whose(); repo == "" {
		return "", "", "", say{404, "No repository calls standards yet.", 0}
	}
	var file struct{ Content, SHA string }
	if err = s.gh.Get(ctx, "repos/"+repo+"/contents/"+settingsFile, &file); missing(err) {
		return "", "", "", say{404, repo + " has no " + settingsFile + ": nobody's settings are in it.", 0}
	} else if err != nil {
		return "", "", "", refused(err)
	}
	raw, err := base64.StdEncoding.DecodeString(strings.ReplaceAll(file.Content, "\n", ""))
	return repo, string(raw), file.SHA, err
}

func (s *Server) standard(ctx context.Context) (Standard, error) {
	repo, text, _, err := s.ownSettings(ctx)
	if err != nil {
		return Standard{}, err
	}
	return s.standardOf(ctx, repo, text), nil
}

func (s *Server) standardOf(ctx context.Context, repo, text string) Standard {
	out := Standard{Repo: repo, Updates: "by itself", Write: []string{}, Repos: []HeldTo{}}
	tomlGet(text, "updates", "when", &out.Updates)
	tomlGet(text, "people", "may_write", &out.Write)
	var some, out_ []string
	all := !tomlGet(text, "", "repositories", &some)
	tomlGet(text, "", "leave_out", &out_)
	s.watch.state.mu.RLock()
	for _, name := range slices.Sorted(maps.Keys(s.watch.state.Repos)) {
		r := s.watch.state.Repos[name]
		if name == repo || r.Name == "" {
			continue
		}
		var skip []string
		tomlGet(text, "repos\x00"+short(name), "skip", &skip)
		one := HeldTo{Name: name, Private: r.Private, Nightly: !slices.ContainsFunc(skip, atNight), Skips: []string{}}
		for _, x := range skip {
			if !atNight(x) {
				one.Skips = append(one.Skips, x)
			}
		}
		out.Repos = append(out.Repos, one)
	}
	s.watch.state.mu.RUnlock()
	for i := range out.Repos {
		one, word := &out.Repos[i], ""
		if one.Private && len(some)+len(out_) > 0 {
			word = s.unnamed(ctx, repo, short(one.Name)) // it is written by its number
		}
		in := func(of []string) bool {
			return slices.Contains(of, short(one.Name)) || word != "" && slices.Contains(of, word)
		}
		one.Held = (all || in(some)) && !in(out_)
	}
	var newer framework
	if out.Version, newer = s.version(ctx, repo); newer.sha != "" {
		out.Newer = newer.day
	}
	return out
}

// version is which one of the framework a copy has, and the newer one there is.
func (s *Server) version(ctx context.Context, repo string) (has string, newer framework) {
	var about struct{ Content string }
	if s.gh.Get(ctx, "repos/"+repo+"/contents/framework.json", &about) != nil {
		return // the framework itself, or a fork of it
	}
	raw, _ := base64.StdEncoding.DecodeString(strings.ReplaceAll(about.Content, "\n", ""))
	var is struct{ From, Commit, Version string }
	_ = json.Unmarshal(raw, &is)
	if newest := s.newestFramework(ctx, is.From); newest.sha != is.Commit {
		newer = newest
	}
	return is.Version, newer
}

type framework struct{ sha, day string }

// newestFramework is the version standards itself has out.
func (s *Server) newestFramework(ctx context.Context, from string) (is framework) {
	var ref struct {
		Object struct{ SHA string }
	}
	if from == "" || s.gh.Get(ctx, "repos/"+from+"/git/ref/tags/v2", &ref) != nil {
		return
	}
	var c struct {
		Commit struct {
			Committer struct{ Date time.Time }
		}
	}
	if s.gh.Get(ctx, "repos/"+from+"/commits/"+ref.Object.SHA, &c) == nil {
		is = framework{ref.Object.SHA, c.Commit.Committer.Date.UTC().Format("2006.01.02")}
	}
	return
}

func (s *Server) setStandard(_ http.ResponseWriter, r *http.Request) (Standard, error) {
	var in StandardDo
	if err := read(r, &in); err != nil {
		return Standard{}, err
	}
	for range 3 {
		repo, was, sha, err := s.ownSettings(r.Context())
		if err != nil {
			return Standard{}, err
		}
		text, what, one, err := s.changes(r.Context(), repo, was, in)
		if err != nil {
			return Standard{}, err
		}
		if text == was {
			return s.standardOf(r.Context(), repo, text), nil
		}
		err = s.gh.Send(r.Context(), http.MethodPut, "repos/"+repo+"/contents/"+settingsFile, map[string]any{"message": what, "content": base64.StdEncoding.EncodeToString([]byte(text)), "sha": sha, "branch": "main"}, nil)
		var no *Refusal
		if errors.As(err, &no) && no.Status == 409 {
			continue // somebody else wrote it this moment
		}
		s.done(r, strings.ToLower(what[:1])+what[1:], repo, err)
		if err != nil {
			return Standard{}, refused(err)
		}
		if one != "" {
			s.reconciles(one)
		}
		s.hub.tell("standard")
		return s.standardOf(r.Context(), repo, text), nil
	}
	return Standard{}, say{409, "The settings were changed elsewhere this moment. Try again.", 0}
}

// changes is the file with one thing changed, what that is in words, and the repository it is about.
func (s *Server) changes(ctx context.Context, repo, text string, in StandardDo) (new, what, one string, err error) {
	switch {
	case in.Updates != nil:
		if !slices.Contains([]string{"by itself", "when I say so"}, *in.Updates) {
			return "", "", "", say{400, "New versions come by themselves, or when you say so.", 0}
		}
		return tomlPut(text, "updates", "when", *in.Updates), "New versions of standards come " + map[bool]string{true: "by themselves", false: "when the owner says so"}[*in.Updates == "by itself"], "", nil
	case in.Write != nil:
		for _, x := range *in.Write {
			if !regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?$`).MatchString(x) {
				return "", "", "", say{400, fmt.Sprintf("%q is no name at GitHub.", x), 0}
			}
		}
		return tomlPut(text, "people", "may_write", append([]string{}, *in.Write...)), "Who may write besides the owner", "", nil
	}
	s.watch.state.mu.RLock()
	known := s.watch.state.Repos[in.Repo] != nil
	s.watch.state.mu.RUnlock()
	if !known || in.Held == nil && in.Nightly == nil {
		return "", "", "", say{400, "Nothing here is to be changed like that.", 0}
	}
	name := short(in.Repo)
	if in.Held != nil {
		// All of them but these, or these alone: what is said of the others and of new ones stays. Everybody can read the
		// file, so a private one is written by its number.
		var some, out []string
		all := !tomlGet(text, "", "repositories", &some)
		tomlGet(text, "", "leave_out", &out)
		word := s.unnamed(ctx, repo, name)
		without := func(of []string) []string {
			return slices.DeleteFunc(slices.Clone(of), func(x string) bool { return x == name || x == word })
		}
		if out = without(out); all && !*in.Held {
			out = append(out, word)
		}
		var v any = out
		if len(out) == 0 {
			v = nil
		}
		if text = tomlPut(text, "", "leave_out", v); !all {
			if some = without(some); *in.Held {
				some = append(some, word)
			}
			text = tomlPut(text, "", "repositories", some)
		}
		return text, word + map[bool]string{true: " is", false: " is not"}[*in.Held] + " held to the standard", name, nil
	}
	table := "repos\x00" + name
	var skip []string
	tomlGet(text, table, "skip", &skip)
	skip = slices.DeleteFunc(skip, atNight)
	if !*in.Nightly {
		skip = append(skip, "nightly")
	}
	var v any = skip
	if len(skip) == 0 {
		v = nil
	}
	return tomlPut(text, table, "skip", v), name + map[bool]string{true: " has", false: " has no"}[*in.Nightly] + " nightly run", "", nil
}

// takeStandard takes the version that waits.
func (s *Server) takeStandard(_ http.ResponseWriter, r *http.Request) (Done, error) {
	repo := s.watch.whose()
	err := s.dispatch(r.Context(), repo, "update.yml", "main", map[string]string{"now": "true"})
	s.done(r, "take the new version of standards", repo, err)
	if err != nil {
		return Done{}, refused(err)
	}
	return Done{true}, nil
}
