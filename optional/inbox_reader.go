// This probe is built in a private temporary copy of the pinned module.
// Only decoded synthetic MIME parts enter it. There is no Gmail service.
package main

import (
	"encoding/json"
	"os"

	"github.com/openclaw/gogcli/internal/gmailcontent"
	"google.golang.org/api/gmail/v1"
)

type result struct {
	Body      string `json:"body"`
	Truncated bool   `json:"truncated"`
	Length    int    `json:"length"`
}

func main() {
	var parts []gmail.MessagePart
	if err := json.NewDecoder(os.Stdin).Decode(&parts); err != nil {
		panic("malformed fixture")
	}
	replies := make([]result, 0, len(parts))
	for i := range parts {
		raw := gmailcontent.BestBodyText(&parts[i])
		body, clipped := truncateUTF8Bytes(raw, 20000)
		replies = append(replies, result{body, clipped, len(raw)})
	}
	if err := json.NewEncoder(os.Stdout).Encode(replies); err != nil {
		panic("write failure")
	}
}
