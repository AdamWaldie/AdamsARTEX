// Package artex embeds the AdamsARTEX arsenal assets — custom tool definitions,
// intercept rules and MCP presets — so a forked ARTEX-Ultra ships them built-in,
// seeded into the database at startup instead of being pushed over the HTTP API
// by the external installer. The same files remain at the repository root so the
// optional installer (scripts/artex_kit.py) can still apply them to a separate,
// unmodified ARTEX checkout.
//
// This package lives at the module root because //go:embed patterns cannot use
// ".." or reach sibling directories of the package; the asset directories
// (custom-tools/, rules/, mcps/) are themselves at the root.
package artex

import (
	"embed"
	"io/fs"
	"path/filepath"
	"sort"
	"strings"
)

//go:embed custom-tools/*.json
var customToolFS embed.FS

//go:embed rules/arsenal-intercept-rules.json
var interceptRulesData []byte

//go:embed mcps/presets.json
var mcpPresetsData []byte

// NamedAsset is one embedded asset and the base name of the file it came from
// (without the .json extension), for stable ordering and error messages.
type NamedAsset struct {
	Name string
	Data []byte
}

// CustomToolDefs returns the raw JSON of every embedded custom-tool definition,
// ordered by file name. Each blob is one tool and can be unmarshalled into
// db.Tool (the JSON field names match that struct's tags).
func CustomToolDefs() ([]NamedAsset, error) {
	entries, err := fs.ReadDir(customToolFS, "custom-tools")
	if err != nil {
		return nil, err
	}
	out := make([]NamedAsset, 0, len(entries))
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), ".json") {
			continue
		}
		b, err := customToolFS.ReadFile(filepath.ToSlash(filepath.Join("custom-tools", e.Name())))
		if err != nil {
			return nil, err
		}
		out = append(out, NamedAsset{
			Name: strings.TrimSuffix(e.Name(), ".json"),
			Data: b,
		})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// InterceptRulesJSON returns the raw JSON array of the arsenal intercept rules.
func InterceptRulesJSON() []byte { return interceptRulesData }

// MCPPresetsJSON returns the raw JSON array of the arsenal MCP presets.
func MCPPresetsJSON() []byte { return mcpPresetsData }
