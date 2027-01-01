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
        {/* Pages fade into each other (@view-transition in globals.css). A fade the browser gives up on (a slow page, a second click) is no fault: nobody needs to hear of it. */}
        <script dangerouslySetInnerHTML={{ __html: `for(const t of ["pagereveal","pageswap"])addEventListener(t,e=>{const v=e.viewTransition;if(v)for(const k of ["ready","finished","updateCallbackDone"])v[k]&&v[k].catch(()=>{})})` }} />
      </head>
      <body>
        <div className="demo">{DEMO ? <DemoBanner /> : "DEV SCAFFOLD: synthetic patients only, not for real patient data"}</div>
        {children}
        <Script id="sw">{`if ("serviceWorker" in navigator) navigator.serviceWorker.register("${BASE}/sw.js");`}</Script>
      </body>
    </html>
  );
}
