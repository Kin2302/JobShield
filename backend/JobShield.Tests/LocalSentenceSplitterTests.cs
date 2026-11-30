using System.Text.Json;
using System.Text.Json.Serialization;
using JobShield.Application;
using JobShield.Infrastructure;
using Xunit;

namespace JobShield.Tests;

public sealed class LocalSentenceSplitterTests
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);

    [Fact]
    public void MatchesAllPythonSplitterParityCasesExactly()
    {
        var casesPath = GetParityCasesPath();
        var doc = JsonSerializer.Deserialize<ParityFile>(File.ReadAllText(casesPath), JsonOptions)
            ?? throw new InvalidDataException("Không đọc được splitter_parity_cases.json.");

        Assert.Equal(12, doc.Cases.Count);

        foreach (var item in doc.Cases)
        {
            var split = LocalSentenceSplitter.Split(item.RawText);
            if (item.ExpectedSegments.Count == 0)
            {
                Assert.Empty(split);
                Assert.Null(SentencePreparation.Prepare(item.RawText, split));
                continue;
            }

            var prepared = SentencePreparation.Prepare(item.RawText, split);
            Assert.NotNull(prepared);
            Assert.Equal(item.ExpectedSegments.Count, prepared.Count);

            for (var i = 0; i < item.ExpectedSegments.Count; i++)
            {
                var expected = item.ExpectedSegments[i];
                var actual = prepared[i];
                Assert.Equal(expected.Id, actual.Id);
                Assert.Equal(expected.Text, actual.Text);
                Assert.Equal(expected.Utf16Start, actual.Start);
                Assert.Equal(expected.Utf16End, actual.End);
                Assert.Equal(actual.Text, item.RawText[actual.Start..actual.End]);
            }
        }
    }

    [Fact]
    public async Task SplitServiceUsesLocalSplitterAndPreservesOffsets()
    {
        var service = new SentenceSplitService();
        const string input = "Tuyển CTV tại nhà. Nộp cọc 300.000đ.";

        var (sentences, source) = await service.SplitAsync(input, CancellationToken.None);

        Assert.Equal("local", source);
        Assert.NotNull(sentences);
        Assert.Equal(2, sentences.Count);
        Assert.Equal("Tuyển CTV tại nhà.", sentences[0].Text);
        Assert.Equal("Nộp cọc 300.000đ.", sentences[1].Text);
        Assert.Equal(input[sentences[0].Start..sentences[0].End], sentences[0].Text);
        Assert.Equal(input[sentences[1].Start..sentences[1].End], sentences[1].Text);
    }

    private static string GetParityCasesPath()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir?.Parent is not null; dir = dir.Parent)
        {
            if (File.Exists(Path.Combine(dir.FullName, "JobShield.slnx")))
            {
                var path = Path.Combine(dir.Parent.FullName, "tests", "evaluation", "splitter_parity_cases.json");
                if (File.Exists(path))
                {
                    return path;
                }
            }
        }
        throw new FileNotFoundException("Không tìm thấy tests/evaluation/splitter_parity_cases.json.");
    }

    private sealed record ParityFile(
        [property: JsonPropertyName("cases")] List<ParityCase> Cases);

    private sealed record ParityCase(
        [property: JsonPropertyName("case_id")] string CaseId,
        [property: JsonPropertyName("raw_text")] string RawText,
        [property: JsonPropertyName("expected_segments")] List<ParitySegment> ExpectedSegments);

    private sealed record ParitySegment(
        [property: JsonPropertyName("id")] string Id,
        [property: JsonPropertyName("text")] string Text,
        [property: JsonPropertyName("utf16_start")] int Utf16Start,
        [property: JsonPropertyName("utf16_end")] int Utf16End);
}
