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
