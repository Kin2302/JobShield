using System.Text.RegularExpressions;

namespace JobShield.Application;

public static partial class LocalSentenceSplitter
{
    private static readonly HashSet<string> Abbreviations = new(StringComparer.OrdinalIgnoreCase)
    {
        "tp", "tnhh", "cp", "sđt", "sdt", "p", "q", "tx", "tt",
        "mr", "ms", "mrs", "dr", "ths", "ts", "th", "a/c", "đ/c"
    };

    [GeneratedRegex(
        @"(?:https?://\S+|www\.\S+|zalo\.me/\S+|t\.me/\S+|[\w.+-]+@[\w-]+\.[\w.-]+)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex UrlOrEmailRegex();

    public static IReadOnlyList<string> Split(string originalText)
    {
        if (string.IsNullOrWhiteSpace(originalText))
        {
            return [];
        }

        var result = new List<string>();
        var pos = 0;
        var n = originalText.Length;

        while (pos <= n)
        {
            var nlIdx = originalText.IndexOf('\n', pos);
            ReadOnlySpan<char> line;
            int nextPos;

            if (nlIdx == -1)
            {
                line = originalText.AsSpan(pos, n - pos);
                nextPos = n + 1;
            }
            else
            {
                var lineEnd = nlIdx > pos && originalText[nlIdx - 1] == '\r'
                    ? nlIdx - 1
                    : nlIdx;
                line = originalText.AsSpan(pos, lineEnd - pos);
                nextPos = nlIdx + 1;
            }

            if (!line.IsWhiteSpace())
            {
                SplitLineIntoSentences(line, result);
            }

            pos = nextPos;
        }

        return result.AsReadOnly();
    }

    private static void SplitLineIntoSentences(ReadOnlySpan<char> line, List<string> output)
    {
        var left = 0;
        var right = line.Length;
        while (left < right && char.IsWhiteSpace(line[left]))
        {
            left++;
        }
        while (right > left && char.IsWhiteSpace(line[right - 1]))
        {
            right--;
        }
        if (left >= right)
        {
            return;
        }

        string? lineString = null;
        var segStart = left;
        var i = left;

        while (i < right)
        {
            var ch = line[i];
            if (ch == ';')
            {
                if (i + 1 < right && char.IsWhiteSpace(line[i + 1]))
                {
                    var segEnd = TrimEnd(line, segStart, i + 1);
                    if (segEnd > segStart)
                    {
                        output.Add(line[segStart..segEnd].ToString());
                    }

                    segStart = SkipWhitespace(line, i + 1, right);
                    i = segStart;
                    continue;
                }

                i++;
                continue;
            }

            if (ch is '.' or '!' or '?')
            {
                var punctEnd = i + 1;
                while (punctEnd < right && line[punctEnd] is '.' or '!' or '?')
                {
                    punctEnd++;
                }

                if (punctEnd < right && char.IsWhiteSpace(line[punctEnd]))
                {
                    var isSingleDot = ch == '.' && punctEnd == i + 1;
                    var skip = isSingleDot && (
                        IsDecimalOrMoneyDot(line, i) ||
                        IsOrdinalAtSegmentStart(line, segStart, i) ||
                        IsAbbreviationBefore(line, i) ||
                        IsInsideUrlOrEmail(line, ref lineString, i));

                    if (!skip)
                    {
                        var segEnd = TrimEnd(line, segStart, punctEnd);
                        if (segEnd > segStart)
                        {
                            output.Add(line[segStart..segEnd].ToString());
                        }

                        segStart = SkipWhitespace(line, punctEnd, right);
                        i = segStart;
                        continue;
                    }
                }

                i = punctEnd;
                continue;
            }

            i++;
        }

        if (segStart < right)
        {
            var segEnd = TrimEnd(line, segStart, right);
            if (segEnd > segStart)
            {
                output.Add(line[segStart..segEnd].ToString());
            }
        }
    }

    private static int TrimEnd(ReadOnlySpan<char> line, int start, int end)
    {
        while (end > start && char.IsWhiteSpace(line[end - 1]))
        {
            end--;
        }
        return end;
    }

    private static int SkipWhitespace(ReadOnlySpan<char> line, int index, int right)
    {
        while (index < right && char.IsWhiteSpace(line[index]))
        {
            index++;
        }
        return index;
    }

    private static bool IsAsciiDigit(char ch) => ch is >= '0' and <= '9';

    private static bool IsDecimalOrMoneyDot(ReadOnlySpan<char> line, int dotIndex) =>
        dotIndex > 0 &&
        dotIndex + 1 < line.Length &&
        IsAsciiDigit(line[dotIndex - 1]) &&
        IsAsciiDigit(line[dotIndex + 1]);

    private static bool IsOrdinalAtSegmentStart(ReadOnlySpan<char> line, int segStart, int dotIndex)
    {
        var prefix = line[segStart..dotIndex].Trim();
        if (prefix.Length is 0 or > 3)
        {
            return false;
        }
        foreach (var ch in prefix)
        {
            if (!IsAsciiDigit(ch))
            {
                return false;
            }
        }
        return true;
    }

    private static bool IsAbbreviationBefore(ReadOnlySpan<char> line, int dotIndex)
    {
        var i = dotIndex - 1;
        while (i >= 0 && (char.IsLetterOrDigit(line[i]) || line[i] is '_' or '/'))
        {
            i--;
        }
        var token = line[(i + 1)..dotIndex];
        return token.Length > 0 && Abbreviations.Contains(token.ToString());
    }

    private static bool IsInsideUrlOrEmail(ReadOnlySpan<char> line, ref string? cachedLine, int dotIndex)
    {
        cachedLine ??= line.ToString();
        foreach (Match match in UrlOrEmailRegex().Matches(cachedLine))
        {
            if (match.Index <= dotIndex && dotIndex < match.Index + match.Length - 1)
            {
                return true;
            }
        }
        return false;
    }
}
