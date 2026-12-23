package server

import (
	"encoding/json"
	"fmt"
	"log"

	artex "github.com/Autumn-27/artex"
	"github.com/Autumn-27/artex/db"
)

// seedArsenalTools seeds the embedded AdamsARTEX custom tools into the tools
// table on first boot. It is gated by a one-time settings flag — like the
// intercept-rule seeds — so a tool the operator later deletes or disables is not
// resurrected on the next restart. Each tool is inserted only if its key is
// absent (SeedCustomToolIfAbsent), so a pre-existing or user-edited row is kept.
func (s *Server) seedArsenalTools() error {
	const flag = "arsenal_custom_tools_v1"
	if v, _, _ := s.m.pg.GetSetting(flag); v == "done" {
		return nil
	}
	defs, err := artex.CustomToolDefs()
	if err != nil {
		return fmt.Errorf("read embedded tool defs: %w", err)
	}
	seeded := 0
	for _, def := range defs {
		var t db.Tool
		if err := json.Unmarshal(def.Data, &t); err != nil {
			return fmt.Errorf("parse tool %s.json: %w", def.Name, err)
		}
		if t.Key == "" {
			return fmt.Errorf("tool %s.json has no key", def.Name)
		}
		if err := s.m.pg.SeedCustomToolIfAbsent(&t); err != nil {
			return fmt.Errorf("seed tool %s: %w", t.Key, err)
		}
		seeded++
	}
	if err := s.m.pg.SetSetting(flag, "done"); err != nil {
		return err
	}
	log.Printf("[arsenal] seeded %d custom tools", seeded)
	return nil
}

// seedArsenalInterceptRules seeds the embedded [Adam] intercept rules into the
// intercept_rules table on first boot (insert-if-absent by name), gated by a
// one-time flag so operator deletes/disables are not resurrected. The arsenal
// rules sit at priority 70-72, below Ultra's built-in denies (80/100).
func (s *Server) seedArsenalInterceptRules() error {
	const flag = "arsenal_intercept_rules_v1"
	if v, _, _ := s.m.pg.GetSetting(flag); v == "done" {
		return nil
	}
	var rules []db.InterceptRule
	if err := json.Unmarshal(artex.InterceptRulesJSON(), &rules); err != nil {
		return fmt.Errorf("parse embedded intercept rules: %w", err)
	}
	for _, r := range rules {
		if r.Name == "" {
			return fmt.Errorf("embedded intercept rule has no name")
		}
		if err := s.m.pg.SeedInterceptRuleIfAbsent(r); err != nil {
			return fmt.Errorf("seed intercept rule %q: %w", r.Name, err)
		}
	}
	if err := s.m.pg.SetSetting(flag, "done"); err != nil {
		return err
	}
	s.m.interceptor.Invalidate()
	log.Printf("[arsenal] seeded %d intercept rules", len(rules))
	return nil
}

// seedArsenalToolConfig registers the arsenal custom-tool keys into the
// intercept-enabled tool set so they enter the intercept / guard / honeypot path
// (closing the gap where custom script tools bypassed the safety rails). It merges
// the keys with the current enabled set — which falls back to Ultra's built-in
// defaults when unset — so the defaults are preserved. Gated by a one-time flag.
func (s *Server) seedArsenalToolConfig() error {
	const flag = "arsenal_tool_config_v1"
	if v, _, _ := s.m.pg.GetSetting(flag); v == "done" {
		return nil
	}
	defs, err := artex.CustomToolDefs()
	if err != nil {
		return fmt.Errorf("read embedded tool defs: %w", err)
	}
	cur, err := s.m.interceptor.GetEnabledTools()
	if err != nil {
		return fmt.Errorf("read enabled tools: %w", err)
	}
	seen := make(map[string]bool, len(cur)+len(defs))
	merged := make([]string, 0, len(cur)+len(defs))
	for _, n := range cur {
		if !seen[n] {
			seen[n] = true
			merged = append(merged, n)
		}
	}
	for _, def := range defs {
		var t struct {
			Key string `json:"key"`
		}
		if err := json.Unmarshal(def.Data, &t); err != nil {
			return fmt.Errorf("parse tool %s.json: %w", def.Name, err)
		}
		if t.Key != "" && !seen[t.Key] {
			seen[t.Key] = true
			merged = append(merged, t.Key)
		}
	}
	if err := s.m.interceptor.SetEnabledTools(merged); err != nil {
		return fmt.Errorf("persist enabled tools: %w", err)
	}
	if err := s.m.pg.SetSetting(flag, "done"); err != nil {
		return err
	}
	log.Printf("[arsenal] registered %d custom tools into the intercept-enabled set (total %d)", len(defs), len(merged))
	return nil
}

// seedArsenalMCP seeds the embedded MCP presets into the mcp_servers table on
// first boot, always DISABLED (the operator enables and configures what they need;
// stdio presets are additionally refused under ARTEX_TOOL_SANDBOX=sandbox). Insert
// -if-absent by name, gated by a one-time flag so deletes/edits are not resurrected.
func (s *Server) seedArsenalMCP() error {
	const flag = "arsenal_mcp_presets_v1"
	if v, _, _ := s.m.pg.GetSetting(flag); v == "done" {
		return nil
	}
	var presets []db.MCPServer
	if err := json.Unmarshal(artex.MCPPresetsJSON(), &presets); err != nil {
		return fmt.Errorf("parse embedded MCP presets: %w", err)
	}
	for i := range presets {
		if presets[i].Name == "" {
			return fmt.Errorf("embedded MCP preset has no name")
		}
		presets[i].Enabled = false // ship disabled regardless of the preset value
		if err := s.m.pg.SeedMCPIfAbsent(&presets[i]); err != nil {
			return fmt.Errorf("seed MCP preset %q: %w", presets[i].Name, err)
		}
	}
	if err := s.m.pg.SetSetting(flag, "done"); err != nil {
		return err
	}
	log.Printf("[arsenal] seeded %d MCP presets (disabled)", len(presets))
	return nil
}
