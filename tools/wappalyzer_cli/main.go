package main

import (
	"encoding/json"
	"io"
	"os"
	"sort"

	wappalyzer "github.com/projectdiscovery/wappalyzergo"
)

type inputPayload struct {
	Headers map[string][]string `json:"headers"`
	HTML    string              `json:"html"`
}

type outputPayload struct {
	Technologies []string `json:"technologies"`
}

func main() {
	raw, err := io.ReadAll(os.Stdin)
	if err != nil {
		os.Exit(1)
	}
	var in inputPayload
	if err := json.Unmarshal(raw, &in); err != nil {
		os.Exit(1)
	}
	wappClient, err := wappalyzer.New()
	if err != nil {
		os.Exit(1)
	}
	fingerprints := wappClient.Fingerprint(in.Headers, []byte(in.HTML))
	techs := make([]string, 0, len(fingerprints))
	for tech := range fingerprints {
		techs = append(techs, tech)
	}
	sort.Strings(techs)
	out := outputPayload{Technologies: techs}
	_ = json.NewEncoder(os.Stdout).Encode(out)
}
