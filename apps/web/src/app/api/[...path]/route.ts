import { NextRequest } from "next/server";

import {
  DEFAULT_API_URL,
  FORWARDED_REQUEST_HEADERS,
  FORWARDED_RESPONSE_HEADERS,
  bodyTooLarge,
  pickHeaders,
  upstreamUrl,
} from "@/lib/api-proxy";

export const dynamic = "force-dynamic";

type Context = { params: Promise<{ path: string[] }> };

async function forward(request: NextRequest, context: Context): Promise<Response> {
  const { path } = await context.params;
  const base = process.env.ADJ_API_URL ?? DEFAULT_API_URL;
  const target = upstreamUrl(base, path, request.nextUrl.search);
  if (target === null) {
    return Response.json({ detail: "That API path is not allowed." }, { status: 400 });
  }
  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  if (hasBody && bodyTooLarge(request.headers.get("content-length"))) {
    return Response.json(
      { detail: "The file is larger than 50 MB. Upload only the JSON results file." },
      { status: 413 },
    );
  }
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers: pickHeaders(request.headers, FORWARDED_REQUEST_HEADERS),
      body: hasBody ? await request.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
    return new Response(upstream.body, {
      status: upstream.status,
      headers: pickHeaders(upstream.headers, FORWARDED_RESPONSE_HEADERS),
    });
  } catch {
    return Response.json(
      { detail: "The Adjudicator API is not reachable. Start it, then refresh this page." },
      { status: 502 },
    );
  }
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const DELETE = forward;
