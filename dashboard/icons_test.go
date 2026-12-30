package main

import (
	"encoding/json"
	"fmt"

	"image/png"
	"os"
	"regexp"
	"strings"
	"testing"
)

// The app's icon is its mark on black, and in a browser's tab the mark alone. Every file is made by web/icon/make.mjs.
func TestTheIcon(t *testing.T) {
	read := func(name string) string {
		t.Helper()
		data, err := os.ReadFile("web/" + name)
		if err != nil {
			t.Fatal(err)
		}
		return string(data)
	}
	// How wide a file is, and how far from its edge the mark begins.
	onBlack := func(name string, wide int) (room float64) {
		t.Helper()
		f, err := os.Open("web/public/" + name)
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		is, err := png.Decode(f)
		if err != nil {
			t.Fatal(err)
		}
		if is.Bounds().Dx() != wide || is.Bounds().Dy() != wide {
			t.Fatalf("%s is %v", name, is.Bounds())
		}
		first := wide
		for y := range wide {
			for x := range wide {
				r, g, b, a := is.At(x, y).RGBA()
				if a != 0xffff {
					t.Fatalf("%s lets something through at %d, %d", name, x, y)
				}
				if r+g+b > 0 {
					first = min(first, x, y, wide-1-x, wide-1-y)
				}
			}
		}
		return float64(first) / float64(wide)
	}
	page := read("index.html")
	home := regexp.MustCompile(`rel="apple-touch-icon" href="/([^"]+)"`).FindStringSubmatch(page)
	if home == nil {
		t.Fatal("the page names no icon for the Home Screen")
	}
	if room := onBlack(home[1], 180); room < 0.15 || room > 0.2 {
		t.Errorf("the Home Screen's has %.2f of room", room)
	}
	for when, scheme := range map[string]string{"day": "light", "night": "dark"} {
		if !strings.Contains(page, `<link rel="icon" href="/icons/tab-`+when+`.svg" type="image/svg+xml" media="(prefers-color-scheme: `+scheme+`)" />`) {
			t.Errorf("the page names no icon for a tab in %s", scheme)
		}
		view := regexp.MustCompile(` viewBox="[^"]+"`)
		if view.ReplaceAllString(read("public/icons/tab-"+when+".svg"), "") != view.ReplaceAllString(read("icon/icon-"+when+".svg"), "") {
			t.Errorf("the tab's by %s is not the drawing: run web/icon/make.mjs", when)
		}
	}
	for file, root := range map[string]string{"manifest.webmanifest": "/", "demo.webmanifest": "/demo/"} {
		var is struct {
			Icons []struct{ Src, Sizes, Type, Purpose string }
		}
		if err := json.Unmarshal([]byte(read("public/"+file)), &is); err != nil {
			t.Fatal(err)
		}
		has := []string{}
		for _, i := range is.Icons {
			wide := 0
			_, _ = fmt.Sscanf(i.Sizes, "%dx", &wide)
			name, ours := strings.CutPrefix(i.Src, root)
			if !ours || i.Type != "image/png" {
				t.Fatalf("%s names %+v", file, i)
			}
			// A launcher that cuts a circle keeps the middle four fifths.
			if room := onBlack(name, wide); i.Purpose == "maskable" && room < 0.2 {
				t.Errorf("%s: %.2f of room is too little for a circle", i.Src, room)
			}
			has = append(has, i.Sizes+" "+i.Purpose)
		}
		if got := strings.Join(has, ", "); got != "192x192 any, 512x512 any, 512x512 maskable" {
			t.Errorf("%s has %s", file, got)
		}
	}
}
