using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using System.Threading.RateLimiting;
using JobShield.Api;
using JobShield.Infrastructure;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Xunit;

namespace JobShield.Tests;

public sealed class SecurityTests
{
    private sealed class StubHttpHandler(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> handler)
        : HttpMessageHandler
    {
        public string? LastRequestBody { get; private set; }
        public Uri? LastRequestUri { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken)
        {
            LastRequestUri = request.RequestUri;
            LastRequestBody = request.Content is null
                ? null
                : await request.Content.ReadAsStringAsync(cancellationToken);
            return await handler(request, cancellationToken);
        }
    }

    [Fact]
    public async Task AnalyzeEndpoint_RejectsOverlongAndNullByteInputs()
    {
        var catalog = ScenarioCatalogLoader.Load();
        var splitService = new SentenceSplitService();
        using var httpClient = new HttpClient { BaseAddress = new Uri("http://127.0.0.1:8001/") };
        var aiClient = new AiServiceClient(httpClient);

        var overlong = new string('a', AnalyzeEndpoint.MaxTextLength + 1);
        var overlongResult = await AnalyzeEndpoint.HandleAsync(
            new AnalyzeRequest(overlong), splitService, aiClient, catalog, CancellationToken.None);
        var nullByteResult = await AnalyzeEndpoint.HandleAsync(
            new AnalyzeRequest("Tin tuyển dụng\0ẩn"), splitService, aiClient, catalog, CancellationToken.None);

        Assert.Equal(StatusCodes.Status400BadRequest, ((IStatusCodeHttpResult)overlongResult).StatusCode);
        Assert.Equal(StatusCodes.Status400BadRequest, ((IStatusCodeHttpResult)nullByteResult).StatusCode);
    }

    [Fact]
    public async Task AnalyzeEndpoint_SendsRawTextAndSentences_AndMapsValidPrediction()
    {
        var handler = new StubHttpHandler((_, _) => Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent(
                """{"label":"suspicious","findings":[{"code":"G01","evidence_sentence_ids":["c2"]}]}""",
                Encoding.UTF8,
                "application/json")
        }));
        using var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:8001/") };
        var aiClient = new AiServiceClient(httpClient);
        var splitService = new SentenceSplitService();
        var catalog = ScenarioCatalogLoader.Load();

        const string input = "Tuyển gấp nhân viên.\nNộp phí hồ sơ 500.000đ.";
        var result = await AnalyzeEndpoint.HandleAsync(
            new AnalyzeRequest(input), splitService, aiClient, catalog, CancellationToken.None);

        Assert.Equal(StatusCodes.Status200OK, ((IStatusCodeHttpResult)result).StatusCode);
        Assert.NotNull(handler.LastRequestBody);

        using var sentJson = JsonDocument.Parse(handler.LastRequestBody);
        Assert.Equal(input, sentJson.RootElement.GetProperty("raw_text").GetString());
        var sentArray = sentJson.RootElement.GetProperty("sentences");
        Assert.Equal(2, sentArray.GetArrayLength());
        Assert.Equal("c1", sentArray[0].GetProperty("id").GetString());
        Assert.Equal("Tuyển gấp nhân viên.", sentArray[0].GetProperty("text").GetString());
        Assert.Equal("c2", sentArray[1].GetProperty("id").GetString());
        Assert.Equal("Nộp phí hồ sơ 500.000đ.", sentArray[1].GetProperty("text").GetString());
    }

    [Theory]
    [InlineData(HttpStatusCode.OK, """{"label":"suspicious","findings":[]}""")]
    [InlineData(HttpStatusCode.OK, """{"label":"not_detected","findings":[{"code":"G01","evidence_sentence_ids":["c1"]}]}""")]
    [InlineData(HttpStatusCode.OK, """{"label":"suspicious","findings":[{"code":"G01","evidence_sentence_ids":["c999"]}]}""")]
    [InlineData(HttpStatusCode.InternalServerError, """{"detail":"internal stack trace"}""")]
    [InlineData(HttpStatusCode.OK, """{invalid json""")]
    public async Task AnalyzeEndpoint_ReturnsGeneric502_WhenAiContractViolatedOrErrors(
        HttpStatusCode statusCode,
        string payload)
    {
        var handler = new StubHttpHandler((_, _) => Task.FromResult(new HttpResponseMessage(statusCode)
        {
            Content = new StringContent(payload, Encoding.UTF8, "application/json")
        }));
        using var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:8001/") };
        var aiClient = new AiServiceClient(httpClient);
        var splitService = new SentenceSplitService();
        var catalog = ScenarioCatalogLoader.Load();

        var result = await AnalyzeEndpoint.HandleAsync(
            new AnalyzeRequest("Tuyển dụng văn phòng."), splitService, aiClient, catalog, CancellationToken.None);

        Assert.Equal(StatusCodes.Status502BadGateway, ((IStatusCodeHttpResult)result).StatusCode);
    }

    [Fact]
    public async Task AnalyzeEndpoint_ReturnsGeneric502_WhenAiServiceUnreachable()
    {
        var handler = new StubHttpHandler((_, _) => throw new HttpRequestException("Connection refused"));
        using var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:8001/") };
        var aiClient = new AiServiceClient(httpClient);
        var splitService = new SentenceSplitService();
        var catalog = ScenarioCatalogLoader.Load();

        var result = await AnalyzeEndpoint.HandleAsync(
            new AnalyzeRequest("Tuyển dụng văn phòng."), splitService, aiClient, catalog, CancellationToken.None);

        Assert.Equal(StatusCodes.Status502BadGateway, ((IStatusCodeHttpResult)result).StatusCode);
    }

    [Fact]
    public async Task HttpPipeline_EnforcesRateLimitBodyLimitAndSecurityHeaders()
    {
        var builder = WebApplication.CreateBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.WebHost.ConfigureKestrel(o => o.Limits.MaxRequestBodySize = 32 * 1024);
        builder.Services.AddRateLimiter(options =>
        {
            options.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
            options.AddPolicy("analyze", httpContext =>
                RateLimitPartition.GetFixedWindowLimiter(
                    httpContext.Connection.RemoteIpAddress?.ToString() ?? "unknown",
                    _ => new FixedWindowRateLimiterOptions
                    {
                        PermitLimit = 3,
                        Window = TimeSpan.FromSeconds(60),
                        QueueLimit = 0
                    }));
        });
        builder.Services.AddSingleton(ScenarioCatalogLoader.Load());
        builder.Services.AddSingleton<ISentenceSplitService, SentenceSplitService>();
        builder.Services.AddHttpClient<AiServiceClient>(c => c.BaseAddress = new Uri("http://127.0.0.1:8001/"));

        await using var app = builder.Build();
        app.Use(async (context, next) =>
        {
            context.Response.Headers["X-Content-Type-Options"] = "nosniff";
            context.Response.Headers["X-Frame-Options"] = "DENY";
            context.Response.Headers["Referrer-Policy"] = "no-referrer";
            context.Response.Headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()";
            context.Response.Headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'";
            await next();
        });
        app.UseRateLimiter();
        app.MapGet("/health", () => Results.Ok(new { status = "ok" }));
        app.MapPost("/api/analyze", AnalyzeEndpoint.HandleAsync).RequireRateLimiting("analyze");

        await app.StartAsync();
        try
        {
            var address = app.Services.GetRequiredService<IServer>()
                .Features.Get<IServerAddressesFeature>()!
                .Addresses.Single();
            using var client = new HttpClient { BaseAddress = new Uri(address) };

            using var healthResp = await client.GetAsync("/health");
            Assert.Equal(HttpStatusCode.OK, healthResp.StatusCode);
            Assert.Equal("nosniff", healthResp.Headers.GetValues("X-Content-Type-Options").Single());
            Assert.Equal("DENY", healthResp.Headers.GetValues("X-Frame-Options").Single());
            Assert.Equal("no-referrer", healthResp.Headers.GetValues("Referrer-Policy").Single());
            Assert.True(healthResp.Headers.Contains("Permissions-Policy"));
            Assert.True(healthResp.Headers.Contains("Content-Security-Policy"));

            using var oversized = await client.PostAsJsonAsync(
                "/api/analyze",
                new { text = new string('x', 40_000) });
            Assert.Equal(HttpStatusCode.RequestEntityTooLarge, oversized.StatusCode);

            using var r1 = await client.PostAsJsonAsync("/api/analyze", new { text = "   " });
            using var r2 = await client.PostAsJsonAsync("/api/analyze", new { text = "   " });
            using var r3 = await client.PostAsJsonAsync("/api/analyze", new { text = "   " });

            Assert.Equal(HttpStatusCode.BadRequest, r1.StatusCode);
            Assert.Equal(HttpStatusCode.BadRequest, r2.StatusCode);
            Assert.Equal(HttpStatusCode.TooManyRequests, r3.StatusCode);
        }
        finally
        {
            await app.StopAsync();
        }
    }

    private sealed class RecordingLoggerFactory : ILoggerFactory
    {
        public List<(LogLevel Level, string Message)> Entries { get; } = [];

        public void AddProvider(ILoggerProvider provider) { }
        public ILogger CreateLogger(string categoryName) => new RecordingLogger(Entries);
        public void Dispose() { }

        private sealed class RecordingLogger(List<(LogLevel, string)> entries) : ILogger
        {
            public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
            public bool IsEnabled(LogLevel logLevel) => true;
            public void Log<TState>(
                LogLevel logLevel,
                EventId eventId,
                TState state,
                Exception? exception,
                Func<TState, Exception?, string> formatter) =>
                entries.Add((logLevel, formatter(state, exception)));
        }
    }

    [Fact]
    public async Task AiServiceClient_ReportsFailureReasons_AndEndpointLogsWithoutPii()
    {
        var handler = new StubHttpHandler((_, _) => Task.FromResult(new HttpResponseMessage(HttpStatusCode.InternalServerError)
        {
            Content = new StringContent("""{"detail":"boom"}""", Encoding.UTF8, "application/json")
        }));
        using var httpClient = new HttpClient(handler) { BaseAddress = new Uri("http://127.0.0.1:8001/") };
        var aiClient = new AiServiceClient(httpClient);
        var splitService = new SentenceSplitService();
        var catalog = ScenarioCatalogLoader.Load();
        using var loggerFactory = new RecordingLoggerFactory();

        const string secretInput = "Tin nhạy cảm chứa SĐT 0909123456 cần bảo mật.";
        var detailed = await aiClient.AnalyzeDetailedAsync(
            secretInput,
            [new JobShield.Application.PreparedSentence("c1", secretInput, 0, secretInput.Length)],
            CancellationToken.None);

        Assert.Null(detailed.Result);
        Assert.Equal("upstream_http_error", detailed.FailureReason);
        Assert.Equal(500, detailed.UpstreamStatusCode);

        var endpointResult = await AnalyzeEndpoint.HandleAsync(
            new AnalyzeRequest(secretInput),
            splitService,
            aiClient,
            catalog,
            CancellationToken.None,
            loggerFactory);

        Assert.Equal(StatusCodes.Status502BadGateway, ((IStatusCodeHttpResult)endpointResult).StatusCode);
        var entry = Assert.Single(loggerFactory.Entries);
        Assert.Equal(LogLevel.Warning, entry.Level);
        Assert.Contains("upstream_http_error", entry.Message);
        Assert.Contains("500", entry.Message);
        Assert.DoesNotContain("0909123456", entry.Message);
        Assert.DoesNotContain("Tin nhạy cảm", entry.Message);
    }
}
