// Working Node.js (v18+) / Browser fetch client example

const BASE_URL = process.env.API_BASE_URL || "http://127.0.0.1:8000";
const VIDEO_URL = process.argv[2] || "https://www.youtube.com/watch?v=jNQXAC9IVRw";
const QUALITY = process.argv[3] || "320";

async function run() {
  const infoRes = await fetch(`${BASE_URL}/api/info?url=${encodeURIComponent(VIDEO_URL)}`);
  const infoJson = await infoRes.json();
  if (infoJson.status !== "success") {
    throw new Error(`${infoJson.code}: ${infoJson.message}`);
  }
  console.log("Title:", infoJson.data.title);

  const convertRes = await fetch(
    `${BASE_URL}/api/convert?url=${encodeURIComponent(VIDEO_URL)}&quality=${encodeURIComponent(QUALITY)}`
  );
  const convertJson = await convertRes.json();
  if (convertJson.status !== "success") {
    throw new Error(`${convertJson.code}: ${convertJson.message}`);
  }

  console.log("Converted:", convertJson.data);
  console.log("Direct Download URL:", `${BASE_URL}${convertJson.data.download_url}`);
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
