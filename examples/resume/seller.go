// Offline seller harness for OfferWatch-Resume-preview-1.
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"regexp"
)

const (
	week      = 604800000
	window    = 10800000
	maxAmount = 999999999999
	maxEpoch  = 253402300799999 - week
	maxPacket = 12582912
)

var (
	seriesPattern = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_.-]{0,47}$`)
	skuPattern    = regexp.MustCompile(`^[A-Z][A-Z0-9_]{0,31}$`)
)

type edit struct {
	offset, total int64
}

type item struct {
	sku       string
	low, high int64
	history   []edit
}

// Field order is wire order. All emitted strings use the plain ASCII subsets
// allowed by the contract, so encoding/json emits them without escapes.
type packet struct {
	At      int64    `json:"at"`
	Catalog string   `json:"catalog"`
	Epoch   int64    `json:"epoch"`
	Firm    int64    `json:"firm"`
	Format  string   `json:"format"`
	Rows    [][3]any `json:"rows"`
	Sale    int64    `json:"sale"`
	Scope   int64    `json:"scope"`
	Series  string   `json:"series"`
	Width   int64    `json:"width"`
}

func integer(value any) (int64, bool) {
	n, ok := value.(json.Number)
	if !ok {
		return 0, false
	}
	i, err := n.Int64()
	return i, err == nil
}

func triple(value any) (string, int64, int64, bool) {
	t, ok := value.([]any)
	if !ok || len(t) != 3 {
		return "", 0, 0, false
	}
	sku, nameOK := t[0].(string)
	a, firstOK := integer(t[1])
	b, secondOK := integer(t[2])
	return sku, a, b, nameOK && firstOK && secondOK
}

func (p *packet) validateHeader(call map[string]any, count int) bool {
	p.Series, _ = call["series"].(string)
	if len(call) != 9 || !seriesPattern.MatchString(p.Series) || count < 1 || count > 100 {
		return false
	}
	for key, dest := range map[string]*int64{
		"epoch": &p.Epoch, "at": &p.At, "firm": &p.Firm, "sale": &p.Sale,
		"scope": &p.Scope, "width": &p.Width,
	} {
		n, ok := integer(call[key])
		if !ok {
			return false
		}
		*dest = n
	}
	switch p.Width {
	case 1, 5, 10, 20, 100:
	default:
		return false
	}
	if p.Epoch < 1 || p.Epoch > maxEpoch {
		return false
	}
	end := p.Epoch + week
	return p.Scope >= 0 && p.Scope < max(1, int64(count)/p.Width) &&
		p.Epoch <= p.At && p.At < end &&
		p.At < p.Firm && p.Firm <= min(end, p.At+5000) &&
		p.At < p.Sale && p.Sale <= end
}

func readHistory(catalog, ledger []any, elapsed int64) ([]item, bool) {
	if len(ledger) < 1 || len(ledger) > 150000 {
		return nil, false
	}
	items := make([]item, len(catalog))
	bySKU := make(map[string]*item, len(items))
	for i, row := range catalog {
		sku, low, high, ok := triple(row)
		if !ok || !skuPattern.MatchString(sku) || bySKU[sku] != nil ||
			low < 1 || high > maxAmount || low > high {
			return nil, false
		}
		items[i] = item{sku: sku, low: low, high: high}
		bySKU[sku] = &items[i]
	}
	for _, row := range ledger {
		sku, offset, total, ok := triple(row)
		product := bySKU[sku]
		if !ok || product == nil || offset < 0 || offset > elapsed || total < 1 || total > maxAmount {
			return nil, false
		}
		if n := len(product.history); n == 0 {
			if offset != 0 {
				return nil, false
			}
		} else {
			last := product.history[n-1]
			if offset <= last.offset || total == last.total {
				return nil, false
			}
		}
		product.history = append(product.history, edit{offset, total})
	}
	for i := range items {
		if len(items[i].history) == 0 {
			return nil, false
		}
	}
	return items, true
}

func (product item) row(epoch, at int64) [3]any {
	h := product.history
	current := h[len(h)-1].total
	intervals := make([][3]int64, 0)
	cutoff := max(epoch, at-window)
	// The suffix maximum is the smallest cap that stayed in range since
	// this edit. Only a higher previous total can add a band of new caps.
	ceiling := current
	for j := len(h) - 1; j > 0 && ceiling <= product.high; j-- {
		when := epoch + h[j].offset
		if when <= cutoff {
			break
		}
		prev := h[j-1].total
		left, right := max(product.low, ceiling), min(product.high, prev-1)
		if left <= right {
			intervals = append(intervals, [3]int64{left, right, when})
		}
		ceiling = max(ceiling, prev)
	}
	return [3]any{product.sku, current, intervals}
}

func sell(line []byte) []byte {
	// A map keeps key matching case-sensitive. UseNumber avoids rounding,
	// and lets us distinguish a literal integer from null, floats and strings.
	var call map[string]any
	var trailing any
	decoder := json.NewDecoder(bytes.NewReader(line))
	decoder.UseNumber()
	if decoder.Decode(&call) != nil || decoder.Decode(&trailing) != io.EOF {
		return nil
	}
	catalog, _ := call["catalog"].([]any)
	ledger, _ := call["ledger"].([]any)
	p := packet{Format: "OfferWatch-Resume-preview-1"}
	if !p.validateHeader(call, len(catalog)) {
		return nil
	}
	items, ok := readHistory(catalog, ledger, p.At-p.Epoch)
	if !ok {
		return nil
	}
	// Validated catalog numbers are positive decimal integer literals.
	encoded, err := json.Marshal(catalog)
	if err != nil {
		return nil
	}
	digest := sha256.Sum256(encoded)
	p.Catalog = hex.EncodeToString(digest[:])
	n := int64(len(items))
	k := max(1, n/p.Width)
	for i, product := range items {
		if int64(i)*k/n == p.Scope {
			p.Rows = append(p.Rows, product.row(p.Epoch, p.At))
		}
	}
	data, err := json.Marshal(p)
	if err != nil || len(data) > maxPacket {
		return nil
	}
	return data
}

func main() {
	lines := bufio.NewScanner(os.Stdin)
	lines.Buffer(make([]byte, 64*1024), (32<<20)+2)
	for lines.Scan() {
		result := sell(lines.Bytes())
		if result == nil {
			result = []byte(`{"status":"reject"}`)
		}
		if _, err := os.Stdout.Write(append(result, '\n')); err != nil {
			return
		}
	}
}
