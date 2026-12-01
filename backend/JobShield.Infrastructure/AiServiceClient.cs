using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using JobShield.Application;

namespace JobShield.Infrastructure;

public sealed record AiCallResult(
    AnalysisResult? Result,
    string? FailureReason,
    int? UpstreamStatusCode = null);

public sealed class AiServiceClient(HttpClient httpClient)
{
    public async Task<AnalysisResult?> AnalyzeAsync(
        string rawText,
        IReadOnlyList<PreparedSentence> sentences,
        CancellationToken cancellationToken) =>
        (await AnalyzeDetailedAsync(rawText, sentences, cancellationToken)).Result;

    public async Task<AiCallResult> AnalyzeDetailedAsync(
        string rawText,
        IReadOnlyList<PreparedSentence> sentences,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();

        if (string.IsNullOrWhiteSpace(rawText) || sentences.Count == 0)
        {
            return new AiCallResult(null, "invalid_request");
        }

        var body = new
        {
            raw_text = rawText,
            sentences = sentences.Select(s => new
            {
                id = s.Id,
                text = s.Text
            })
        };

        try
        {
            using var response = await httpClient.PostAsJsonAsync(
                "analyze", body, cancellationToken);

            var statusCode = (int)response.StatusCode;
            if (!response.IsSuccessStatusCode)
            {
                return new AiCallResult(null, "upstream_http_error", statusCode);
            }

            var prediction = await response.Content.ReadFromJsonAsync<PredictionJson>(
                cancellationToken: cancellationToken);

            var parsed = ReadResult(prediction, sentences);
            return parsed is null
                ? new AiCallResult(null, "contract_violation", statusCode)
                : new AiCallResult(parsed, null, statusCode);
        }
        catch (HttpRequestException)
        {
            return new AiCallResult(null, "network_error");
        }
        catch (JsonException)
        {
            return new AiCallResult(null, "invalid_json");
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            return new AiCallResult(null, "timeout");
        }
    }

    private static AnalysisResult? ReadResult(
        PredictionJson? prediction,
        IReadOnlyList<PreparedSentence> sentences)
    {
        if (prediction?.Label is not ("suspicious" or "not_detected") ||
            prediction.Findings is null)
        {
            return null;
        }

        bool hasFindings = prediction.Findings.Count > 0;
        if ((prediction.Label == "suspicious") != hasFindings)
        {
            return null;
        }

        var sentIds = sentences.Select(s => s.Id).ToHashSet(StringComparer.Ordinal);
        var findings = new List<Finding>(prediction.Findings.Count);

        foreach (var item in prediction.Findings)
        {
            if (item is null ||
                string.IsNullOrWhiteSpace(item.Code) ||
                item.EvidenceSentenceIds is not { Count: > 0 } ids ||
                ids.Any(id => !sentIds.Contains(id)))
            {
                return null;
            }

            findings.Add(new Finding(item.Code, ids.AsReadOnly()));
        }

        return new AnalysisResult(prediction.Label, findings.AsReadOnly());
    }

    private sealed record PredictionJson(
        [property: JsonPropertyName("label")] string? Label,
        [property: JsonPropertyName("findings")] List<FindingJson?>? Findings);

    private sealed record FindingJson(
        [property: JsonPropertyName("code")] string? Code,
        [property: JsonPropertyName("evidence_sentence_ids")] List<string>? EvidenceSentenceIds);
}
