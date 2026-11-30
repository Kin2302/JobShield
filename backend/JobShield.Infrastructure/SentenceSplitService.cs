using JobShield.Application;

namespace JobShield.Infrastructure;

public interface ISentenceSplitService
{
    Task<(IReadOnlyList<PreparedSentence>? Sentences, string SplitSource)> SplitAsync(
        string originalText,
        CancellationToken cancellationToken);
}

public sealed class SentenceSplitService : ISentenceSplitService
{
    public Task<(IReadOnlyList<PreparedSentence>? Sentences, string SplitSource)> SplitAsync(
        string originalText,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var localSplit = LocalSentenceSplitter.Split(originalText);
        var localPrepared = SentencePreparation.Prepare(originalText, localSplit);
        return Task.FromResult((localPrepared, "local"));
    }
}
