"""Apply the explicit fallback guard to the pinned, isolated proxy build."""
from pathlib import Path

source = Path(__file__).resolve().parents[1] / ".build/CLIProxyAPI/sdk/api/handlers/handlers_routing.go"
text = source.read_text()
anchor = "func (h *BaseAPIHandler) getRequestDetailsWithOptions(modelName string, allowImageModel, allowSpeechModel bool) (providers []string, normalizedModel string, err *interfaces.ErrorMessage) {\n"
guard = '''\t// Pickachu aliases require a successful policy decision; plugin failure must not fall through.
\tif name := strings.ToLower(strings.TrimSpace(modelName)); strings.HasPrefix(name, "smart-") || strings.HasPrefix(name, "pickachoose") {
\t\treturn nil, "", &interfaces.ErrorMessage{StatusCode: http.StatusServiceUnavailable, Error: fmt.Errorf("pickachu_required: smart routing policy is unavailable")}
\t}
'''
if guard not in text:
    if text.count(anchor) != 1:
        raise SystemExit("Pinned host contract changed; inspect before patching")
    source.write_text(text.replace(anchor, anchor + guard))
print("Pinned proxy fallback guard prepared")
