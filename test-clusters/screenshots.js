#!/usr/bin/env node
//
// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
//
// Take the README's screenshots (docs/screenshots/) from a cluster that runs
// the monitoring stack, through an SSM port forward to nginx on the head or
// login node. test-clusters/README.md, "Screenshots for the README", says
// how to run it.
//
// The script signs in to Grafana as admin, opens each page in headless
// Chrome at 1920 px wide, in kiosk mode and with a fixed time range, and
// writes one PNG per page. Before each shot it rewrites the page's text:
// instance IDs, IPv4 and IPv6 addresses, ip-a-b-c-d host names, AWS PCS
// IDs, file system, VPC and subnet IDs, 12-digit numbers and the names given
// with --replace become placeholders. It fails when the page's text still
// holds one afterwards.
//
// The admin password is read from Parameter Store with the AWS CLI into
// memory. It is never printed and never written to a file.
//
// The script sends that password to https://localhost:<port> and doesn't
// check the server's certificate, because nginx's is self-signed. So
// whatever listens on that port gets the password. --port must be the
// local port of your own SSM port forward, and that port forward must be
// open when the script runs.
"use strict";

const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const USAGE = `Usage: node test-clusters/screenshots.js --port <local port> --password-parameter <name>
           --region <region> --out <dir> [--replace OLD=NEW ...] [--gpu-node <host name>]

Takes the seven screenshots of docs/screenshots/ from a cluster that runs
the monitoring stack.

  --port <local port>          The local port of an SSM port forward to port
                               443 of the head or login node. connect.sh
                               prints the command that opens it. The script
                               sends the admin password to this port without
                               checking the certificate: it must be your own
                               port forward, and open.
  --password-parameter <name>  The Parameter Store name of the Grafana admin
                               password, such as
                               /parallelcluster/<cluster-name>/grafana/admin-password.
  --region <region>            The AWS Region of that parameter.
  --out <dir>                  The directory for the PNG files. It is created
                               when it doesn't exist.
  --replace OLD=NEW            Replace the text OLD with NEW on every page,
                               for example the cluster's name. May be given
                               several times.
  --gpu-node <host name>       The host name of a GPU compute node. Compute
                               Node Details is then shot for the first
                               compute node other than this one.
  --help                       Print this text.

Needs Node.js 18 or later, the puppeteer-core module, Chrome or Chromium
(set CHROME_PATH when it isn't found), and the AWS CLI with credentials that
may read the parameter.`;

// The pages, in the order of the README. range is the time range in seconds
// that ends when the script starts.
const SHOTS = [
    { file: "landing-page.png", path: "/" },
    { file: "dashboard-list.png", path: "/grafana/dashboards?kiosk" },
    { file: "cluster-summary.png", uid: "r9_U2AzGz", range: 3600 },
    { file: "compute-node-list.png", uid: "compute-node-list", range: 900 },
    { file: "compute-node-details.png", uid: "compute-node-details", range: 900, node: true },
    { file: "gpu-node-list.png", uid: "gpu-node-list", range: 3600 },
    { file: "cluster-costs.png", uid: "cluster-costs", range: 86400 },
];

const WIDTH = 1920;
// The height of the two pages that are not dashboards.
const PAGE_HEIGHT = 1080;
// The viewport's height for a dashboard. Grafana loads only the panels in
// view, so the viewport is taller than every dashboard, and the image is
// then cut below the last panel.
const DASHBOARD_HEIGHT = 8000;
// How long a page gets to draw its panels after the network went quiet.
const SETTLE_MS = 10000;
const CHROME_PATHS = [
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];

class UsageError extends Error {}

function parseArgs(argv) {
    const options = { replace: [] };
    const names = {
        "--port": "port", "--password-parameter": "parameter", "--region": "region",
        "--out": "out", "--gpu-node": "gpuNode",
    };
    for (let i = 0; i < argv.length; i++) {
        const arg = argv[i];
        if (arg === "--help" || arg === "-h") {
            options.help = true;
            continue;
        }
        if (arg !== "--replace" && !(arg in names)) {
            throw new UsageError(`unknown argument: ${arg}`);
        }
        i++;
        if (i >= argv.length) {
            throw new UsageError(`${arg} needs a value`);
        }
        if (arg === "--replace") {
            const at = argv[i].indexOf("=");
            const from = argv[i].slice(0, at);
            const to = argv[i].slice(at + 1);
            if (at < 1 || to === "") {
                throw new UsageError("--replace needs OLD=NEW, both not empty");
            }
            // The page is rewritten again whenever it changes, so NEW must
            // not hold OLD: it would be replaced again and again.
            if (to.includes(from)) {
                throw new UsageError(`--replace ${argv[i]}: NEW must not contain OLD`);
            }
            options.replace.push({ from, to });
        } else {
            options[names[arg]] = argv[i];
        }
    }
    if (options.help) {
        return options;
    }
    for (const [flag, key] of [["--port", "port"], ["--password-parameter", "parameter"],
        ["--region", "region"], ["--out", "out"]]) {
        if (!options[key]) {
            throw new UsageError(`${flag} is required`);
        }
    }
    if (!/^[0-9]+$/.test(options.port) || Number(options.port) < 1 || Number(options.port) > 65535) {
        throw new UsageError("--port needs a port number");
    }
    return options;
}

function chromePath() {
    if (process.env.CHROME_PATH) {
        return process.env.CHROME_PATH;
    }
    const found = CHROME_PATHS.find((candidate) => fs.existsSync(candidate));
    if (!found) {
        throw new Error("Chrome was not found: set CHROME_PATH to a Chrome or Chromium binary");
    }
    return found;
}

// The Grafana admin password, read into memory. Nothing here prints it.
function readPassword(region, parameter) {
    let value;
    try {
        value = execFileSync("aws", ["ssm", "get-parameter", "--region", region, "--name", parameter,
            "--with-decryption", "--query", "Parameter.Value", "--output", "text"],
        { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
    } catch (e) {
        const reason = String(e.stderr || e.message).trim().split("\n").pop();
        throw new Error(`could not read the parameter ${parameter}: ${reason}`);
    }
    value = value.replace(/\r?\n$/, "");
    if (value === "") {
        throw new Error(`the parameter ${parameter} is empty`);
    }
    return value;
}

// Runs in the page. Rewrites every text node, and the value of every input,
// and keeps doing so when the page changes, so that a refresh of a panel
// can't bring an identifier back before the shot. state holds the
// placeholder of every value seen so far, so that a value gets the same
// placeholder on every page, and is returned with the counts. The function
// remembers the text that it wrote into each node: what the page writes
// there later is a real value again, also when it looks like a placeholder.
function rewritePage(names, state) {
    if (!window.__screenshots) {
        const kinds = [
            ["instance-id", "\\bi-[0-9a-f]{8,17}\\b"],
            ["file-system-id", "\\bfs-[0-9a-f]{8,17}\\b"],
            ["vpc-id", "\\bvpc-[0-9a-f]{8,17}\\b"],
            ["subnet-id", "\\bsubnet-[0-9a-f]{8,17}\\b"],
            ["ip-host-name", "\\bip-\\d{1,3}-\\d{1,3}-\\d{1,3}-\\d{1,3}\\b"],
            ["ipv4-address", "\\b\\d{1,3}(?:\\.\\d{1,3}){3}\\b"],
            ["12-digit-number", "\\b\\d{12}\\b"],
            // A cluster's or a node group's ID.
            ["pcs-id", "\\bpcs_[a-z0-9]{10}\\b"],
            // Eight groups, or a form with "::" and a group on each side, a
            // prefix that ends in "::", or "::" and two groups or more. A
            // time such as 12:34:56 has neither, and ::1 has one group.
            ["ipv6-address", "(?<![\\w:.])(?:(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
                + "|(?:[0-9A-Fa-f]{1,4}:){1,7}(?::[0-9A-Fa-f]{1,4}){1,7}|(?:[0-9A-Fa-f]{1,4}:){1,7}:"
                + "|::(?:[0-9A-Fa-f]{1,4}:){1,6}[0-9A-Fa-f]{1,4})(?![\\w:]|\\.\\d)"],
        ];
        const escaped = names
            .map((name) => name.from)
            .sort((a, b) => b.length - a.length)
            .map((text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
        const groups = kinds.map((kind) => `(${kind[1]})`);
        if (escaped.length) {
            groups.unshift(`(${escaped.join("|")})`);
            kinds.unshift(["name", ""]);
        }
        const hexId = (prefix, n) => prefix + (BigInt("0x0123456789abcdef0") + BigInt(n)).toString(16).padStart(17, "0");
        const address = (n) => `10.0.${Math.floor(n / 240)}.${10 + (n % 240)}`;
        // Loopback and the unspecified address identify nothing.
        const exempt = new Set(["127.0.0.1", "0.0.0.0"]);
        const self = {
            pattern: new RegExp(groups.join("|"), "g"),
            kinds: kinds.map((kind) => kind[0]),
            state,
            counts: {},
            // The text that this function wrote into a node or an input.
            written: new WeakMap(),
            // The placeholder of a value, or the value when it is exempt.
            placeholder(kind, value) {
                const map = this.state;
                if (kind === "name") {
                    return names.find((name) => name.from === value).to;
                }
                if (kind === "ip-host-name") {
                    return "ip-" + this.placeholder("ipv4-address", value.slice(3).replace(/-/g, ".")).replace(/\./g, "-");
                }
                if (exempt.has(value)) {
                    return value;
                }
                if (!(value in map.values)) {
                    const n = map.next[kind] || 0;
                    map.next[kind] = n + 1;
                    let made;
                    if (kind === "ipv4-address") {
                        made = address(n);
                    } else if (kind === "ipv6-address") {
                        made = `2001:db8::${(0x10 + n).toString(16)}`;
                    } else if (kind === "pcs-id") {
                        made = "pcs_ng" + String(n + 1).padStart(8, "0");
                    } else if (kind === "12-digit-number") {
                        made = String(123456789012 + n);
                    } else {
                        made = hexId({
                            "instance-id": "i-", "file-system-id": "fs-", "vpc-id": "vpc-", "subnet-id": "subnet-",
                        }[kind], n);
                    }
                    map.values[value] = made;
                    map.issued.push(made);
                }
                return map.values[value];
            },
            kind(found) {
                return this.kinds[found.findIndex((group) => group !== undefined)];
            },
            // text with its identifiers replaced.
            rewrite(text) {
                return text.replace(this.pattern, (match, ...found) => {
                    const kind = this.kind(found);
                    const made = this.placeholder(kind, match);
                    if (made !== match) {
                        this.counts[kind] = (this.counts[kind] || 0) + 1;
                    }
                    return made;
                });
            },
            node(node) {
                if (node.nodeType === Node.TEXT_NODE) {
                    const parent = node.parentNode && node.parentNode.nodeName;
                    if (parent === "SCRIPT" || parent === "STYLE" || this.written.get(node) === node.nodeValue) {
                        return;
                    }
                    const made = this.rewrite(node.nodeValue);
                    this.written.set(node, made);
                    if (made !== node.nodeValue) {
                        node.nodeValue = made;
                    }
                } else if (node.nodeType === Node.ELEMENT_NODE) {
                    if ((node.nodeName === "INPUT" || node.nodeName === "TEXTAREA")
                        && this.written.get(node) !== node.value) {
                        const made = this.rewrite(node.value || "");
                        this.written.set(node, made);
                        if (made !== node.value) {
                            node.value = made;
                        }
                    }
                    for (const child of node.childNodes) {
                        this.node(child);
                    }
                }
            },
            // What the patterns still match in the text that the page
            // shows, per kind. The placeholders and the exempt addresses
            // don't count. This reads the page's text as a whole, so it
            // also finds an identifier that is split over two nodes, which
            // the rewrite of each node can't see.
            left() {
                const texts = [document.body.innerText];
                for (const input of document.querySelectorAll("input, textarea")) {
                    texts.push(input.value || "");
                }
                const issued = new Set(this.state.issued);
                for (const made of this.state.issued) {
                    if (/^[0-9.]+$/.test(made) && made.includes(".")) {
                        issued.add("ip-" + made.replace(/\./g, "-"));
                    }
                }
                const left = {};
                for (const text of texts) {
                    for (const match of text.matchAll(this.pattern)) {
                        const kind = this.kind(match.slice(1));
                        if (!issued.has(match[0]) && !exempt.has(match[0])) {
                            left[kind] = (left[kind] || 0) + 1;
                        }
                    }
                }
                return left;
            },
        };
        window.__screenshots = self;
        new MutationObserver((changes) => {
            for (const change of changes) {
                if (change.type === "characterData") {
                    self.node(change.target);
                }
                for (const added of change.addedNodes) {
                    self.node(added);
                }
            }
        }).observe(document.body, { subtree: true, childList: true, characterData: true });
    }
    const self = window.__screenshots;
    self.node(document.body);
    return { state: self.state, counts: self.counts, left: self.left() };
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function summary(counts) {
    const parts = Object.keys(counts).sort().map((kind) => `${kind}=${counts[kind]}`);
    return parts.length ? parts.join(" ") : "nothing";
}

async function signIn(page, base, password) {
    await page.goto(`${base}/grafana/login`, { waitUntil: "networkidle0", timeout: 60000 });
    const login = await page.evaluate(async (secret) => {
        const response = await fetch("/grafana/login", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify({ user: "admin", password: secret }),
        });
        return response.status;
    }, password);
    const user = await page.evaluate(async () => {
        const response = await fetch("/grafana/api/user", { credentials: "same-origin" });
        try {
            return (await response.json()).login || "";
        } catch (e) {
            return "";
        }
    });
    if (login !== 200 || user !== "admin") {
        throw new Error(`the sign-in to Grafana as admin failed (HTTP ${login})`);
    }
}

// The host names of the compute nodes that Prometheus scrapes, sorted.
async function computeNodes(page) {
    const result = await page.evaluate(async () => {
        const query = encodeURIComponent('node_uname_info{instance_name="Compute"}');
        const response = await fetch(`/prometheus/api/v1/query?query=${query}`, { credentials: "same-origin" });
        if (response.status !== 200) {
            return { status: response.status, names: [] };
        }
        const body = await response.json();
        return { status: 200, names: body.data.result.map((series) => series.metric.nodename) };
    });
    if (result.status !== 200) {
        throw new Error(`/prometheus/ answered HTTP ${result.status} to the query for the compute nodes`);
    }
    return [...new Set(result.names)].sort();
}

async function shoot(page, base, shot, options, context) {
    let url = base + shot.path;
    if (shot.uid) {
        url = `${base}/grafana/d/${shot.uid}/?orgId=1&from=${context.end - shot.range * 1000}&to=${context.end}`;
        if (shot.node) {
            url += `&var-node=${encodeURIComponent(context.node)}`;
        }
        url += "&kiosk";
    }
    await page.setViewport({ width: WIDTH, height: shot.uid ? DASHBOARD_HEIGHT : PAGE_HEIGHT });
    const response = await page.goto(url, { waitUntil: "networkidle0", timeout: 120000 });
    if (!response || response.status() !== 200) {
        throw new Error(`${shot.file}: ${shot.path || shot.uid} answered HTTP ${response ? response.status() : "nothing"}`);
    }
    await sleep(SETTLE_MS);

    const target = path.join(options.out, shot.file);
    const check = (result) => {
        if (Object.keys(result.left).length) {
            throw new Error(`${shot.file}: the page's text still holds identifiers after the replacement `
                + `(${summary(result.left)}): no image was kept`);
        }
    };
    let result = await page.evaluate(rewritePage, options.replace, context.state);
    check(result);
    // Let the browser draw the rewritten text.
    await sleep(500);
    const screenshot = { path: target };
    if (shot.uid) {
        const bottom = await page.evaluate(() => Math.max(0, ...[...document.querySelectorAll("[data-viz-panel-key]")]
            .map((panel) => panel.getBoundingClientRect().bottom)));
        if (bottom === 0) {
            throw new Error(`${shot.file}: the dashboard ${shot.uid} shows no panel`);
        }
        if (bottom >= DASHBOARD_HEIGHT) {
            throw new Error(`${shot.file}: the dashboard is taller than ${DASHBOARD_HEIGHT} px: raise DASHBOARD_HEIGHT`);
        }
        // The clip stays inside the viewport, which is DASHBOARD_HEIGHT tall.
        screenshot.clip = { x: 0, y: 0, width: WIDTH, height: Math.min(Math.ceil(bottom) + 16, DASHBOARD_HEIGHT) };
        // With a clip, puppeteer captures beyond the viewport unless told
        // otherwise. Chrome then lays the page out again, and Grafana's
        // panels are missing from the image.
        screenshot.captureBeyondViewport = false;
    }
    await page.screenshot(screenshot);
    // The page as it was shot, checked again.
    result = await page.evaluate(rewritePage, options.replace, context.state);
    context.state = result.state;
    try {
        check(result);
    } catch (e) {
        fs.unlinkSync(target);
        throw e;
    }
    console.log(`${shot.file}: replaced ${summary(result.counts)}; wrote ${target}`);
}

async function main(argv) {
    const options = parseArgs(argv);
    if (options.help) {
        console.log(USAGE);
        return;
    }
    let puppeteer;
    try {
        puppeteer = require("puppeteer-core");
    } catch (e) {
        throw new Error("the puppeteer-core module was not found: install it and set NODE_PATH, "
            + "as test-clusters/README.md says");
    }
    const executablePath = chromePath();
    const password = readPassword(options.region, options.parameter);
    fs.mkdirSync(options.out, { recursive: true });
    const base = `https://localhost:${options.port}`;
    // nginx has a self-signed certificate.
    const browser = await puppeteer.launch({
        executablePath, headless: true, acceptInsecureCerts: true,
        defaultViewport: { width: WIDTH, height: PAGE_HEIGHT },
    });
    try {
        const page = await browser.newPage();
        await signIn(page, base, password);
        const nodes = (await computeNodes(page)).filter((name) => name !== options.gpuNode);
        if (!nodes.length) {
            throw new Error("Prometheus scrapes no compute node"
                + (options.gpuNode ? ` other than ${options.gpuNode}` : "") + ": Compute Node Details has nothing to show");
        }
        const context = {
            // One end for every time range, on a full minute.
            end: Math.floor(Date.now() / 60000) * 60000,
            node: nodes[0],
            state: { values: {}, issued: [], next: {} },
        };
        for (const shot of SHOTS) {
            await shoot(page, base, shot, options, context);
        }
        const kinds = {};
        for (const [kind, n] of Object.entries(context.state.next)) {
            kinds[kind] = n;
        }
        console.log(`Distinct values replaced: ${summary(kinds)}`);
        console.log(`Wrote ${SHOTS.length} files to ${options.out}. Look at each before you publish it: `
            + "text that a page draws in a canvas, such as a graph's axis, is not rewritten.");
    } finally {
        await browser.close();
    }
}

if (require.main === module) {
    main(process.argv.slice(2)).catch((e) => {
        if (e instanceof UsageError) {
            console.error(`${e.message}\n\n${USAGE}`);
            process.exit(2);
        }
        console.error(`screenshots.js: ${e.message}`);
        process.exit(1);
    });
}

module.exports = { parseArgs, rewritePage };
