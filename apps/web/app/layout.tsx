import type { Metadata } from "next";
import localFont from "next/font/local";
import "@ezchain/ui/tokens.css";
import "./ui.css";
import "./brand.css";
import "./orb.css";
import { HydrationMarker } from "./hydration-marker";
import { ThemeBootstrap } from "@/components/theme-toggle";

const geist = localFont({
	src: "./fonts/geist-latin-var.woff2",
	variable: "--font-geist",
	display: "swap",
	weight: "300 800",
});

const geistMono = localFont({
	src: "./fonts/geist-mono-latin-var.woff2",
	variable: "--font-geist-mono",
	display: "swap",
	weight: "400 700",
});

export const metadata: Metadata = {
	title: "ezCHAIN — trading workstation",
	description:
		"Open-source, multi-chain crypto trading workstation. Paper first, your keys, your strategies.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
	return (
		<html
			lang="en"
			className={`${geist.variable} ${geistMono.variable}`}
			data-theme="dark"
			suppressHydrationWarning
		>
			<body suppressHydrationWarning>
				<ThemeBootstrap />
				<HydrationMarker />
				{children}
			</body>
		</html>
	);
}
