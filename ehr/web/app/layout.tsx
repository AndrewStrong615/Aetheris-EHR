import "./globals.css";
import type { Metadata, Viewport } from "next";
import Script from "next/script";
import { Google_Sans_Flex } from "next/font/google";
import { DemoBanner } from "@/components/Demo";
import { BASE, DEMO } from "@/lib/api";

export const metadata: Metadata = { title: "Aetheris EHR", manifest: BASE + "/manifest.webmanifest", icons: BASE + "/icon.svg" };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#f3f5fa" };

// One typeface for everything (Google Sans Flex, open licence): friendly round letters, clear figures. Downloaded at build time and served
// with the app (no request to Google from the browser), so every computer shows the same letters.
const sans = Google_Sans_Flex({ subsets: ["latin"], variable: "--font-sans", display: "swap", axes: ["ROND"] });

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={sans.variable}>
      <head>
        {/* Pages fade into each other (@view-transition in globals.css). A fade the browser gives up on (a slow page, a second click, the Back button) is no fault and the page is there all the same:
            it must not look like an error of the app. Only the browser's own words about a fade are kept quiet, nothing else.
            No fade to the sign-in page and none from one record to another: one patient's page never lies over the next one, not even for a tenth of a second. */}
        <script dangerouslySetInnerHTML={{ __html: `addEventListener("unhandledrejection",e=>{const r=e.reason;if(r instanceof DOMException&&/^(View )?transition was /i.test(r.message)){e.preventDefault();e.stopImmediatePropagation()}});addEventListener("pageswap",e=>{const t=e.viewTransition,u=e.activation&&e.activation.entry&&e.activation.entry.url;if(!t||!u)return;const a=new URL(location.href),b=new URL(u),x=a.searchParams.get("id"),y=b.searchParams.get("id");if(b.pathname==="${BASE}/"||x&&y&&x!==y)t.skipTransition()})` }} />
      </head>
      <body>
        <div className="demo">{DEMO ? <DemoBanner /> : "DEV SCAFFOLD: synthetic patients only, not for real patient data"}</div>
        {children}
        <Script id="sw">{`if ("serviceWorker" in navigator) navigator.serviceWorker.register("${BASE}/sw.js");`}</Script>
      </body>
    </html>
  );
}
