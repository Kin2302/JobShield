namespace JobShield.Application;

public sealed record PreparedSentence(
    string Id,
    string Text,
    int Start,
    int End);

public static class SentencePreparation
{
    public static IReadOnlyList<PreparedSentence>? Prepare(
        string originalText,
        IReadOnlyList<string> sentences)
    {
        if (sentences.Count == 0)
        {
            return null;
        }

        var result = new List<PreparedSentence>(sentences.Count);
        var position = 0;

        foreach (var rawSentence in sentences)
        {
            if (string.IsNullOrWhiteSpace(rawSentence))
            {
                return null;
            }

            var sentenceText = rawSentence.AsSpan().Trim();

            while (position < originalText.Length &&
                   char.IsWhiteSpace(originalText[position]))
            {
                position++;
            }

            if (!originalText.AsSpan(position)
                    .StartsWith(sentenceText, StringComparison.Ordinal))
            {
                return null;
            }

            var start = position;
            position += sentenceText.Length;

            result.Add(new PreparedSentence(
                Id: $"c{result.Count + 1}",
                Text: originalText[start..position],
                Start: start,
                End: position));
        }

        if (!originalText.AsSpan(position).IsWhiteSpace())
        {
            return null;
        }

        return result.AsReadOnly();
    }
}
