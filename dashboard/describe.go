package main

import (
	_ "embed"
	"encoding/json"
	"net/http"
	"reflect"
	"slices"
	"strings"
	"time"
)

// The API describes itself: each route is made with the type it answers, and openapi.json is read from those
// types. So the description cannot say anything else than what is sent.

type door int

const (
	open  door = iota // anyone
	mine              // the owner's browser, or an app that was let in
	pages             // the owner's browser only
)

// param is something in a route's address.
type param struct {
	name, says string
	one        []string // what it may be, where that is a list
	number     bool
}

type about struct {
	id, says string
	asks     []param // after the question mark
	path     []param // what a {part} may be, where that is a list
	takes    any     // the body
	may      bool    // it may be left out
}

type route struct {
	method, path string
	door         door
	about
	gives reflect.Type
}

func serve[T any](s *Server, m *http.ServeMux, d door, pattern string, a about, h func(http.ResponseWriter, *http.Request) (T, error)) {
	method, path, _ := strings.Cut(pattern, " ")
	s.api = append(s.api, route{method, path, d, a, reflect.TypeFor[T]()})
	m.Handle(pattern, s.json(func(w http.ResponseWriter, r *http.Request) (any, error) { return h(w, r) }, d))
}

// Words are what the page calls each state, so that an app calls it the same.
type Words struct {
	State  map[string]string `json:"state"`   // of a run, a job, a test and a pull request, its `merge` and `review`
	NotYet map[string]string `json:"not_yet"` // why a pull request cannot be merged, by its `merge`
	Mode   map[string]string `json:"mode"`    // what kind of run it is
}

//go:embed web/src/words.json
var wordsFile []byte

var words = func() (w Words) {
	if err := json.Unmarshal(wordsFile, &w); err != nil {
		panic(err) // it is part of the program
	}
	return w
}()

type obj = map[string]any

// openAPI is the description of everything under /api/v1.
func openAPI(all []route) obj {
	defs, paths := obj{}, obj{}
	for _, r := range all {
		if !strings.HasPrefix(r.path, "/api/v1/") {
			continue
		}
		op := obj{"operationId": r.id, "summary": r.says}
		if r.door == open {
			op["security"] = []obj{}
		}
		params := []obj{}
		for part := range strings.SplitSeq(r.path, "/") {
			name, is := strings.CutPrefix(part, "{")
			if name = strings.TrimSuffix(name, "}"); !is {
				continue
			}
			p := param{name: name, number: name == "number" || name == "id" || name == "job"}
			if at := slices.IndexFunc(r.about.path, func(x param) bool { return x.name == name }); at >= 0 {
				p = r.about.path[at]
			}
			params = append(params, p.describe("path"))
		}
		for _, p := range r.asks {
			params = append(params, p.describe("query"))
		}
		if len(params) > 0 {
			op["parameters"] = params
		}
		if r.takes != nil {
			op["requestBody"] = obj{"required": !r.may, "content": obj{"application/json": obj{"schema": schema(reflect.TypeOf(r.takes), defs)}}}
		}
		op["responses"] = obj{
			"200":     obj{"description": "It is done, or here it is.", "content": obj{"application/json": obj{"schema": schema(r.gives, defs)}}},
			"default": obj{"description": "It was not done, and why.", "content": obj{"application/json": obj{"schema": schema(reflect.TypeFor[Wrong](), defs)}}},
		}
		at, _ := paths[r.path].(obj)
		if at == nil {
			at = obj{}
			paths[r.path] = at
		}
		at[strings.ToLower(r.method)] = op
	}
	paths["/api/v1/events"] = obj{"get": obj{"operationId": "events", "summary": eventsSay(),
		"responses": obj{"200": obj{"description": "It goes on until one side ends it.", "content": obj{"text/event-stream": obj{"schema": obj{"type": "string"}}}}}}}
	paths["/api/v1/pictures/{owner}/{name}/{commit}/{path}"] = obj{"get": obj{"operationId": "picture",
		"summary":    "A picture of a repository as it is at a commit (40 characters). `path` may have slashes in it. What a description or a comment shows of a private repository has its address here.",
		"parameters": []obj{param{name: "owner"}.describe("path"), param{name: "name"}.describe("path"), param{name: "commit"}.describe("path"), param{name: "path"}.describe("path")},
		"responses": obj{"200": obj{"description": "The picture.", "content": obj{"image/*": obj{"schema": obj{"type": "string", "format": "binary"}}}},
			"default": obj{"description": "It could not be shown.", "content": obj{"application/json": obj{"schema": obj{"$ref": "#/components/schemas/Wrong"}}}}}}}
	return obj{
		"openapi": "3.1.0",
		"info": obj{"title": "The standards dashboard", "version": "1",
			"description": "What the dashboard's page shows and does, for other programs. It grows: fields, routes and words of a list are added, and none is taken away or changes its meaning, so leave out what you do not know. Every GET answers with an ETag. See docs/dashboard.md, For other programs."},
		"security":   []obj{{"app": []string{}}},
		"paths":      paths,
		"components": obj{"securitySchemes": obj{"app": obj{"type": "http", "scheme": "bearer", "description": "The token POST /api/v1/pair gave."}}, "schemas": defs},
	}
}

func (p param) describe(in string) obj {
	kind := obj{"type": "string"}
	if p.number {
		kind = obj{"type": "integer", "format": "int64"}
	}
	if p.one != nil {
		kind["enum"] = p.one
	}
	out := obj{"name": p.name, "in": in, "schema": kind}
	if in == "path" {
		out["required"] = true
	}
	if p.says != "" {
		out["description"] = p.says
	}
	return out
}

func schema(t reflect.Type, defs obj) obj {
	switch {
	case t == reflect.TypeFor[time.Time]():
		return obj{"type": "string", "format": "date-time"}
	case t.Kind() == reflect.Pointer:
		return schema(t.Elem(), defs)
	}
	switch t.Kind() {
	case reflect.String:
		return obj{"type": "string"}
	case reflect.Bool:
		return obj{"type": "boolean"}
	case reflect.Int:
		return obj{"type": "integer"}
	case reflect.Int64:
		return obj{"type": "integer", "format": "int64"}
	case reflect.Float64:
		return obj{"type": "number"}
	case reflect.Slice:
		return obj{"type": "array", "items": schema(t.Elem(), defs)}
	case reflect.Map:
		return obj{"type": "object", "additionalProperties": schema(t.Elem(), defs)}
	case reflect.Struct:
		if _, there := defs[t.Name()]; !there {
			defs[t.Name()] = obj{} // (one may hold itself)
			defs[t.Name()] = fields(t, defs)
		}
		return obj{"$ref": "#/components/schemas/" + t.Name()}
	}
	panic("the API cannot describe a " + t.String())
}

func fields(t reflect.Type, defs obj) obj {
	props, must := obj{}, []string{}
	var add func(reflect.Type)
	add = func(t reflect.Type) {
		for i := range t.NumField() {
			f := t.Field(i)
			if f.Anonymous && f.Tag.Get("json") == "" {
				add(f.Type)
				continue
			}
			name, how, _ := strings.Cut(f.Tag.Get("json"), ",")
			if name == "" || name == "-" {
				continue
			}
			s, left := schema(f.Type, defs), strings.Contains(how, "omit")
			if one := f.Tag.Get("one"); one != "" { // a list that may grow
				s = obj{"anyOf": []obj{{"type": "string", "enum": strings.Split(one, ",")}, {"type": "string"}}}
			}
			if f.Type.Kind() == reflect.Pointer && !left {
				s = obj{"anyOf": []obj{s, {"type": "null"}}}
			}
			props[name] = s
			if !left {
				must = append(must, name)
			}
		}
	}
	add(t)
	return obj{"type": "object", "properties": props, "required": must}
}

// eventsSay is the stream in words, with every name there is.
func eventsSay() string {
	out := "A stream of names (server-sent events, one `data:` each), each saying what to read again. A name comes within 200 ms of GitHub's webhook or a job's report. Nothing the API answers changes without one, but for what only the passing of time changes (the days and weeks of metrics, a test that has been quarantined long enough). Names that come together are sent together, each once; one may come again a moment later. The names:"
	for _, n := range nameList {
		out += "\n- `" + n.name + "`: " + n.says + "."
	}
	return out + "\n\n`build:…` comes first and names the program: another one after a deployment. `here` comes every 15 seconds and says only that the connection lives. What was told while nobody listened is not told again: read what is shown once more after connecting. The stream has no end of its own; a token does not run out while one is open, and a stream ends at once when its token does. A client leaves out a name it does not know."
}
