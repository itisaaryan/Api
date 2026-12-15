<?php
// Working PHP cURL client example

$baseUrl = getenv("API_BASE_URL") ?: "http://127.0.0.1:8000";
$videoUrl = $argv[1] ?? "https://www.youtube.com/watch?v=jNQXAC9IVRw";
$quality = $argv[2] ?? "320";

$endpoint = sprintf(
    "%s/api/convert?url=%s&quality=%s",
    rtrim($baseUrl, "/"),
    urlencode($videoUrl),
    urlencode($quality)
);

$ch = curl_init($endpoint);
curl_setopt_array($ch, [
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT => 300,
]);
$body = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
$curlErr = curl_error($ch);
curl_close($ch);

if ($body === false) {
    fwrite(STDERR, "Request failed: {$curlErr}\n");
    exit(1);
}

$payload = json_decode($body, true);
if ($httpCode !== 200 || ($payload["status"] ?? "") !== "success") {
    fwrite(STDERR, "API Error ({$httpCode}): " . ($payload["message"] ?? "Unknown error") . "\n");
    exit(1);
}

$data = $payload["data"];
$downloadUrl = rtrim($baseUrl, "/") . $data["download_url"];
$outFile = $data["video_id"] . ".mp3";
file_put_contents($outFile, fopen($downloadUrl, "rb"));

echo "Saved {$outFile} ({$data['filesize']}, {$data['quality']})\n";
