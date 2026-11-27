import type { Metadata } from "next";
import localFont from "next/font/local";
import "@ezchain/ui/tokens.css";
import "./ui.css";
import "./brand.css";
import "./orb.css";
import { HydrationMarker } from "./hydration-marker";
import { ThemeBootstrap } from "@/components/theme-toggle";

const sora = localFont({
	src: "./fonts/sora-latin-var.woff2",
	variable: "--font-sora",
	display: "swap",
	weight: "300 800",
});

const unbounded = localFont({
	src: "./fonts/unbounded-latin-var.woff2",
	variable: "--font-unbounded",
	display: "swap",
	weight: "400 800",
});

const jetbrainsMono = localFont({
	src: "./fonts/jetbrains-mono-latin-var.woff2",
	variable: "--font-jetbrains-mono",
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
			className={`${sora.variable} ${unbounded.variable} ${jetbrainsMono.variable}`}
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
