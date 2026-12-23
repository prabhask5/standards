// serve runs the fake on its own: go run ./fakegithub/serve, then start the dashboard with
// GITHUB_API=http://localhost:8081 GITHUB_TOKEN=FAKE.
package main

import (
	"log"
	"net/http"
	"os"
	"time"

	"standards/dashboard/fakegithub"
)

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8081"
	}
	log.Fatal(http.ListenAndServe("127.0.0.1:"+port, fakegithub.New(time.Now())))
}
