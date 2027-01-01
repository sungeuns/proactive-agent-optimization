// An offline OfferWatch-Run-1 consumer. Only replies go to stdout.
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

const (
	maxTime  = 9999999999
	maxPrice = 999999999999
	maxBody  = 2 << 20
	maxCall  = 16 << 20
	window   = 10800
)

var (
	seriesName = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_.-]{0,47}$`)
	skuName    = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$`)
	errReject  = errors.New("reject")
)

type Watch struct {
	Series string `json:"series"`
	SKU    string `json:"sku"`
	Cap    int64  `json:"cap"`
	Stop   int64  `json:"stop"`
}

type Reply struct {
	Status   string `json:"status"`
	Observed int64  `json:"observed,omitempty"`
	OverAt   int64  `json:"over_at,omitempty"`
	Total    int64  `json:"total,omitempty"`
}

// State is for trusted local storage only. A closed watch retains just its status.
type State struct {
	Watch       *Watch  `json:"watch,omitempty"`
	Clock       int64   `json:"clock,omitempty"`
	Registered  int64   `json:"registered,omitempty"`
	Times       []int64 `json:"times,omitempty"`
	Prices      []int64 `json:"prices,omitempty"`
	Fingerprint string  `json:"fingerprint,omitempty"`
	Pending     *Reply  `json:"pending,omitempty"`
	Closed      string  `json:"closed,omitempty"`
}

// NewState validates a private watch before its mandatory first sync.
func NewState(w Watch) (State, error) {
	if !seriesName.MatchString(w.Series) || !skuName.MatchString(w.SKU) ||
		w.Cap < 1 || w.Cap > maxPrice || w.Stop < 1 || w.Stop > maxTime {
		return State{}, errReject
	}
	return State{Watch: &w}, nil
}

// Parse the public grammar directly so even discarded rows must be canonical.
type cursor string

func (c *cursor) eat(prefix string) bool {
	if !strings.HasPrefix(string(*c), prefix) {
		return false
	}
	*c = (*c)[len(prefix):]
	return true
}

func (c *cursor) numbers(limit int, ceiling int64) ([]int64, bool) {
	if !c.eat("[") {
		return nil, false
	}
	values := make([]int64, 0, limit)
	for len(values) < limit {
		if len(*c) == 0 || (*c)[0] < '1' || (*c)[0] > '9' {
			return nil, false
		}
		var value int64
		for len(*c) > 0 && (*c)[0] >= '0' && (*c)[0] <= '9' {
			value = value*10 + int64((*c)[0]-'0')
			if value > ceiling {
				return nil, false
			}
			*c = (*c)[1:]
		}
		values = append(values, value)
		if c.eat("]") {
			return values, true
		}
		if !c.eat(",") {
			break
		}
	}
	return nil, false
}

type packet struct {
	times, prices []int64
}

func parsePacket(body string, w Watch, at int64) (packet, error) {
	c := cursor(body)
	if !c.eat(`["OfferWatch-Run-1","` + w.Series + `",`) {
		return packet{}, errReject
	}
	times, ok := c.numbers(8, maxTime)
	if !ok || times[len(times)-1] != at || !c.eat(",[") {
		return packet{}, errReject
	}
	for i := 1; i < len(times); i++ {
		if times[i] <= times[i-1] {
			return packet{}, errReject
		}
	}
	p := packet{times: times}
	seen := make(map[string]bool)
	prev := ""
	for c != "]]" {
		if len(seen) == 2000 || (prev != "" && !c.eat(",")) || !c.eat(`["`) {
			return packet{}, errReject
		}
		end := strings.IndexByte(string(c), '"')
		if end < 1 || end > 50 {
			return packet{}, errReject
		}
		sku := string(c[:end])
		c = c[end:]
		key := strings.ToLower(sku)
		if !skuName.MatchString(sku) || sku <= prev || seen[key] || !c.eat(`",`) {
			return packet{}, errReject
		}
		seen[key] = true
		prev = sku
		prices, ok := c.numbers(len(times), maxPrice)
		if !ok || !c.eat("]") {
			return packet{}, errReject
		}
		if sku == w.SKU {
			p.prices = prices
		}
	}
	return p, nil
}

// A gap between packets proves nothing about the old prices.
func (s State) overlap(p packet) (bool, error) {
	start, _ := slices.BinarySearch(s.Times, p.times[0])
	if p.times[0] < s.Times[0] {
		return false, errReject
	}
	k := len(s.Times) - start
	if k == 0 {
		return false, nil
	}
	if k >= len(p.times) || !slices.Equal(s.Times[start:], p.times[:k]) {
		return false, errReject
	}
	shared := len(p.prices) - (len(p.times) - k)
	// Zero shared prices locates the gap exactly at the previous observation.
	// A negative count locates it later, leaving shared prices unspecified.
	if shared >= 0 {
		count := min(k, len(s.Prices))
		if !slices.Equal(p.prices[:shared], s.Prices[len(s.Prices)-count:]) {
			return false, errReject
		}
	}
	return true, nil
}

func (s State) review(p packet, now int64) *Reply {
	if s.Registered == 0 || len(s.Prices) == 0 || len(p.prices) == 0 {
		return nil
	}
	total := p.prices[len(p.prices)-1]
	if total > s.Watch.Cap {
		return nil
	}
	cutoff := max(s.Times[len(s.Times)-1], s.Registered, now-window)
	offset := len(p.times) - len(p.prices)
	for i := len(p.prices) - 2; i >= 0 && p.times[i+offset] >= cutoff; i-- {
		if p.prices[i] > s.Watch.Cap {
			return &Reply{Status: "review", Observed: p.times[len(p.times)-1], OverAt: p.times[i+offset], Total: total}
		}
	}
	return nil
}

type event struct {
	kind, body string
	now, at    int64
}

func parseEvent(raw json.RawMessage) (event, error) {
	// Slot five catches extra elements even when the decoder drops the rest.
	var parts [5]json.RawMessage
	var e event
	if !utf8.Valid(raw) || json.Unmarshal(raw, &parts) != nil || json.Unmarshal(parts[0], &e.kind) != nil {
		return event{}, errReject
	}
	switch e.kind {
	case "withdraw":
		if parts[1] != nil {
			return event{}, errReject
		}
		return e, nil
	case "sync":
		if parts[4] != nil || json.Unmarshal(parts[3], &e.body) != nil || len(e.body) == 0 || len(e.body) > maxBody {
			return event{}, errReject
		}
	case "peek", "take":
		if parts[3] != nil {
			return event{}, errReject
		}
	default:
		return event{}, errReject
	}
	if json.Unmarshal(parts[1], &e.now) != nil || json.Unmarshal(parts[2], &e.at) != nil ||
		e.at < 1 || e.at > e.now || e.now > maxTime {
		return event{}, errReject
	}
	return e, nil
}

func closeWatch(status string) (State, Reply, error) {
	return State{Closed: status}, Reply{Status: status}, nil
}

// Apply returns a new snapshot without mutating s. Rejection preserves s,
// including the clock and any review that was pending before the event.
func (s State) Apply(raw json.RawMessage) (State, Reply, error) {
	e, err := parseEvent(raw)
	if err != nil || (s.Closed == "" && (s.Watch == nil || (s.Clock == 0 && e.kind != "sync"))) {
		return s, Reply{}, errReject
	}
	if e.kind == "withdraw" {
		return closeWatch("withdrawn")
	}
	if s.Closed != "" {
		return closeWatch(s.Closed)
	}
	if e.now < s.Clock || (s.Clock == 0 && e.now >= s.Watch.Stop) {
		return s, Reply{}, errReject
	}
	if e.now >= s.Watch.Stop {
		return closeWatch("expired")
	}
	next := s
	next.Clock = e.now
	if next.Pending != nil && e.now-next.Pending.OverAt > window {
		next.Pending = nil
	}
	var last int64
	if s.Clock != 0 {
		last = s.Times[len(s.Times)-1]
	}
	if e.kind != "sync" {
		if e.at != last {
			return s, Reply{}, errReject
		}
		if next.Pending == nil {
			return next, Reply{Status: "empty"}, nil
		}
		reply := *next.Pending
		if e.kind == "take" {
			next.Pending = nil
		}
		return next, reply, nil
	}
	p, err := parsePacket(e.body, *s.Watch, e.at)
	if err != nil || e.at < last {
		return s, Reply{}, errReject
	}
	hash := sha256.Sum256([]byte(e.body))
	fingerprint := hex.EncodeToString(hash[:])
	if e.at == last {
		if s.Fingerprint != fingerprint {
			return closeWatch("conflict")
		}
		return next, Reply{Status: "replay"}, nil
	}
	next.Pending = nil
	if last != 0 {
		shared, err := s.overlap(p)
		if err != nil {
			return s, Reply{}, errReject
		}
		if shared {
			next.Pending = s.review(p, e.now)
		}
	}
	if s.Registered == 0 && len(p.prices) > 0 {
		next.Registered = e.now
	}
	next.Times, next.Prices, next.Fingerprint = p.times, p.prices, fingerprint
	return next, Reply{Status: "stored"}, nil
}

type response struct {
	Status  string  `json:"status"`
	Results []Reply `json:"results,omitempty"`
}

func run(line []byte) response {
	reject := response{Status: "reject"}
	var call, fields map[string]json.RawMessage
	var w Watch
	// Use exact field names. Struct decoding would accept case variants.
	if !utf8.Valid(line) || json.Unmarshal(line, &call) != nil || len(call) != 2 ||
		json.Unmarshal(call["watch"], &fields) != nil || len(fields) != 4 ||
		json.Unmarshal(fields["series"], &w.Series) != nil || json.Unmarshal(fields["sku"], &w.SKU) != nil ||
		json.Unmarshal(fields["cap"], &w.Cap) != nil || json.Unmarshal(fields["stop"], &w.Stop) != nil {
		return reject
	}
	s, err := NewState(w)
	if err != nil {
		return reject
	}
	events := json.NewDecoder(bytes.NewReader(call["events"]))
	if token, err := events.Token(); err != nil || token != json.Delim('[') {
		return reject
	}
	out := response{Status: "ok"}
	for events.More() {
		var raw json.RawMessage
		if len(out.Results) == 128 || events.Decode(&raw) != nil {
			return reject
		}
		var reply Reply
		s, reply, err = s.Apply(raw)
		if err != nil {
			return reject
		}
		out.Results = append(out.Results, reply)
	}
	if len(out.Results) == 0 {
		return reject
	}
	return out
}

func main() {
	in := bufio.NewReaderSize(os.Stdin, maxCall+1)
	out := json.NewEncoder(os.Stdout)
	for {
		line, err := in.ReadSlice('\n')
		if err == io.EOF && len(line) == 0 {
			return
		}
		reply := response{Status: "reject"}
		if err == bufio.ErrBufferFull {
			// Drain the oversized call so the next line stays independent.
			for err == bufio.ErrBufferFull {
				_, err = in.ReadSlice('\n')
			}
		} else {
			reply = run(bytes.TrimSuffix(line, []byte{'\n'}))
		}
		if out.Encode(reply) != nil || err != nil {
			return
		}
	}
}
