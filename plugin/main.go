package main

/*
#include <stdint.h>
#include <stdlib.h>
typedef struct { void* ptr; size_t len; } cliproxy_buffer;
typedef int (*host_call)(void*, const char*, const uint8_t*, size_t, cliproxy_buffer*);
typedef void (*host_free)(void*, size_t);
typedef struct { uint32_t abi_version; void* host_ctx; host_call call; host_free free_buffer; } cliproxy_host_api;
typedef int (*plugin_call)(char*, uint8_t*, size_t, cliproxy_buffer*);
typedef void (*plugin_free)(void*, size_t);
typedef void (*plugin_shutdown)(void);
typedef struct { uint32_t abi_version; plugin_call call; plugin_free free_buffer; plugin_shutdown shutdown; } cliproxy_plugin_api;
extern int pickachuCall(char*, uint8_t*, size_t, cliproxy_buffer*);
extern void pickachuFree(void*, size_t);
extern void pickachuShutdown(void);
*/
import "C"

import (
    "bytes"
    "encoding/json"
    "io"
    "net/http"
    "os"
    "strings"
    "sync"
    "time"
    "unsafe"
)

func main() {}

// Options live under plugins.configs.pik-a-choose in the CLIProxyAPI config; management clients show these fields.
var fields = []map[string]any{
    {"Name": "policy-url", "Type": "string", "Default": "http://127.0.0.1:8090", "Description": "Pik-a-Choose policy service that picks the model"},
    {"Name": "internal-key-file", "Type": "string", "Default": "/runtime/internal-key", "Description": "File holding the policy service's internal key"},
    {"Name": "system-model", "Type": "string", "Default": "", "Description": "System 1 for routing decisions: laya, or a model ID on the policy's OpenAI-compatible endpoint. Empty uses the policy's .env setting"},
}

var (
    mu      sync.RWMutex
    options = map[string]string{}
)

func option(name string) string {
    mu.RLock()
    defer mu.RUnlock()
    if value := options[name]; value != "" { return value }
    for _, field := range fields {
        if field["Name"] == name { return field["Default"].(string) }
    }
    return ""
}

// configure stores the plugin's options and answers with a schema version the host understands.
func configure(raw []byte) uint32 {
    var req struct { ConfigYAML []byte `json:"config_yaml"`; SchemaVersion uint32 `json:"schema_version"` }
    _ = json.Unmarshal(raw, &req)
    parsed := map[string]string{}
    var flow map[string]any // a JSON config file reaches plugins as a one-line flow mapping
    if json.Unmarshal(req.ConfigYAML, &flow) == nil {
        for key, value := range flow {
            if text, isText := value.(string); isText { parsed[key] = text }
        }
    } else {
        // shortcut: block YAML is read as top-level "key: value" scalars only, which is all the declared fields use; parse YAML if a field nests.
        for _, line := range strings.Split(string(req.ConfigYAML), "\n") {
            if key, value, found := strings.Cut(line, ":"); found && line == strings.TrimLeft(line, " \t") {
                parsed[strings.TrimSpace(key)] = strings.Trim(strings.TrimSpace(value), `"'`)
            }
        }
    }
    mu.Lock()
    options = parsed
    mu.Unlock()
    if req.SchemaVersion > 0 && req.SchemaVersion < 8 { return req.SchemaVersion }
    return 8
}

//export cliproxy_plugin_init
func cliproxy_plugin_init(host *C.cliproxy_host_api, plugin *C.cliproxy_plugin_api) C.int {
    if plugin == nil { return 1 }
    plugin.abi_version = 1
    plugin.call = C.plugin_call(C.pickachuCall)
    plugin.free_buffer = C.plugin_free(C.pickachuFree)
    plugin.shutdown = C.plugin_shutdown(C.pickachuShutdown)
    return 0
}

//export pickachuFree
func pickachuFree(ptr unsafe.Pointer, _ C.size_t) { C.free(ptr) }

//export pickachuShutdown
func pickachuShutdown() {}

func ok(value any) []byte { b, _ := json.Marshal(map[string]any{"ok": true, "result": value}); return b }
func deny() []byte {
    b, _ := json.Marshal(map[string]any{"ok":false,"error":map[string]any{"code":"pickachu_rejected","message":"Pickachu could not select an eligible route; inspect the portal recommendation","http_status":503,"retryable":false}})
    return b
}
func self() []byte { return ok(map[string]any{"Handled":true,"TargetKind":"self"}) }

func handle(method string, raw []byte) []byte {
    switch method {
    case "plugin.register", "plugin.reconfigure":
        return ok(map[string]any{"schema_version":configure(raw),"metadata":map[string]any{"name":"pik-a-choose","version":"0.2.0","author":"mistercorea","GitHubRepository":"https://github.com/tyou0/pik-a-choose","ConfigFields":fields},
            "capabilities":map[string]any{"model_router":true,"model_registrar":true,"executor":true,"executor_model_scope":"static",
                "executor_input_formats":[]string{"openai"},"executor_output_formats":[]string{"openai"}}})
    case "model.register":
        models := []any{}
        for id, name := range map[string]string{"pickachoose":"Pik-a-Choose","pickachoose-claude":"Pik-a-Choose (Claude)","pickachoose-codex":"Pik-a-Choose (Codex)"} {
            // The smallest candidate window (GPT-6.x, 272k) keeps clients compacting before any routed model overflows.
            models = append(models,map[string]any{"ID":id,"Object":"model","OwnedBy":"pik-a-choose","DisplayName":name,"ContextLength":272000,"InputTokenLimit":272000,"OutputTokenLimit":128000,"SupportedInputModalities":[]string{"text"},"SupportedOutputModalities":[]string{"text"}})
        }
        return ok(map[string]any{"Provider":"pik-a-choose","Models":models})
    case "model.route":
        var req struct { RequestedModel string; AvailableProviders []string }
        if json.Unmarshal(raw,&req) != nil { return self() }
        name := strings.ToLower(strings.TrimSpace(req.RequestedModel))
        if !strings.HasPrefix(name,"smart-") && !strings.HasPrefix(name,"pickachoose") { return ok(map[string]any{"Handled":false}) }
        key, err := os.ReadFile(option("internal-key-file"))
        if err != nil { return self() }
        request, err := http.NewRequest("POST",strings.TrimRight(option("policy-url"),"/")+"/internal/route",bytes.NewReader(raw))
        if err != nil { return self() }
        request.Header.Set("Content-Type","application/json")
        request.Header.Set("Authorization","Bearer "+strings.TrimSpace(string(key)))
        if model := option("system-model"); model != "" { request.Header.Set("X-Pickachu-System-Model",model) }
        client := http.Client{Timeout:30*time.Second}
        response, err := client.Do(request)
        if err != nil { return self() }
        defer response.Body.Close()
        body, err := io.ReadAll(io.LimitReader(response.Body,100000))
        var decision struct { Model string `json:"model"`; Family string `json:"family"`; Reason string `json:"reason"` }
        if err != nil || response.StatusCode != 200 || json.Unmarshal(body,&decision) != nil || decision.Model == "" {
            return self()
        }
        // A host with native Claude/Codex auth runs the model on that provider; the isolated proxy only has its upstream.
        target := "openai-compatible-subscription"
        for _, provider := range req.AvailableProviders {
            if strings.EqualFold(provider,decision.Family) { target = strings.ToLower(provider) }
        }
        return ok(map[string]any{"Handled":true,"TargetKind":"provider","Target":target,"TargetModel":decision.Model,"Reason":decision.Reason})
    case "executor.identifier": return ok(map[string]string{"identifier":"pik-a-choose"})
    case "executor.execute", "executor.execute_stream", "executor.count_tokens": return deny()
    case "plugin.quiesce", "plugin.shutdown": return ok(map[string]any{})
    default: return deny()
    }
}

//export pickachuCall
func pickachuCall(method *C.char, request *C.uint8_t, length C.size_t, response *C.cliproxy_buffer) C.int {
    if response == nil || method == nil { return 1 }
    response.ptr = nil; response.len = 0
    result := deny()
    func() {
        // A panic must not cross into the host, which serves every client; denied routes fail closed instead.
        defer func() { _ = recover() }()
        result = handle(C.GoString(method),C.GoBytes(unsafe.Pointer(request),C.int(length)))
    }()
    response.ptr = C.CBytes(result); response.len = C.size_t(len(result))
    return 0
}
