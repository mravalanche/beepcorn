// SPDX-License-Identifier: AGPL-3.0-only
import { type ReactNode, useId, useState } from "react";
import { Button, Dialog } from "./primitives";
import { useMedia } from "./use-media";
import brandMark from "./brand-mark.svg";

const destinations = [
  { label: "Cards", href: "/" },
  { label: "Library", href: "/library" },
  { label: "Print", href: "/print" },
  { label: "Activity", href: "/activity" },
  { label: "Settings", href: "/settings" },
] as const;

function selectedPath(activePath: string, href: string) {
  const path = activePath.replace(/\/$/, "") || "/";
  if (href === "/") return path === "/" || path === "/cards" || path === "/pair" || path.startsWith("/cards/");
  return path === href || path.startsWith(`${href}/`);
}

export function AppNav({ activePath }: { activePath: string }) {
  return (
    <nav aria-label="Main" className="ui-navigation">
      <ul>
        {destinations.map(({ href, label }) => (
          <li key={href}>
            <a href={href} aria-current={selectedPath(activePath, href) ? "page" : undefined}>
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function CompactMenu({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="quiet" aria-label="Open menu" aria-haspopup="dialog" aria-expanded={open}
        onClick={(event) => {
          // Safari doesn't focus a tapped button before the dialog records its opener.
          event.currentTarget.focus();
          setOpen(true);
        }}>
        <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24">
          <path d="M3 5h18M3 12h18M3 19h18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      </Button>
      <Dialog title="Menu" variant="menu" open={open} onClose={() => setOpen(false)}>
        {children}
      </Dialog>
    </>
  );
}

export function AppShell({ activePath = "/", showNavigation = true, tools, children }: {
  activePath?: string;
  showNavigation?: boolean;
  tools?: ReactNode;
  children: ReactNode;
}) {
  const compact = useMedia("(width < 62rem)");
  const controls = (
    <>
      {showNavigation && <AppNav activePath={activePath} />}
      {tools && <div className="ui-shell-tools">{tools}</div>}
    </>
  );
  return (
    <div className="ui-shell">
      <a href="#main-content" className="ui-skip">Skip to content</a>
      <header className="ui-shell-header">
        <div className="ui-shell-bar" data-compact={compact}>
          <a href="/" className="ui-brand" aria-label="Beepcorn home">
            <img src={brandMark} alt="" width="44" height="44" />
            <span>beepcorn</span>
          </a>
          {compact && (showNavigation || tools)
            ? <CompactMenu key={showNavigation ? "main" : "locked"}>{controls}</CompactMenu>
            : controls}
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="ui-shell-main">{children}</main>
      <footer className="ui-shell-footer"><a href="/source">Source code</a></footer>
    </div>
  );
}

type PageHeaderProps = {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
};

export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <header className="ui-page-header">
      <div>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="ui-page-actions">{actions}</div>}
    </header>
  );
}

type PageProps = PageHeaderProps & { children: ReactNode };

export function Page({ children, ...heading }: PageProps) {
  return <div className="ui-page"><PageHeader {...heading} />{children}</div>;
}

export function CollectionPage({ filters, children, ...heading }: PageProps & {
  filters?: ReactNode;
}) {
  return (
    <Page {...heading}>
      {filters}
      {children}
    </Page>
  );
}

export function SettingsPage(props: PageProps) {
  return <div className="ui-centered"><Page {...props} /></div>;
}

export function ActivityList({ label = "Activity entries", children }: {
  label?: string;
  children: ReactNode;
}) {
  return <ol className="ui-activity-list" role="list" aria-label={label}>{children}</ol>;
}

export function PrintWorkspace({ queue, settings, preview, ...heading }: PageHeaderProps & {
  queue?: ReactNode;
  settings: ReactNode;
  preview: ReactNode;
}) {
  const settingsId = useId();
  const previewId = useId();
  return (
    <Page {...heading}>
      {queue}
      <div className="ui-workspace">
        <section aria-labelledby={settingsId} className="ui-panel">
          <h2 id={settingsId}>Sheet settings</h2>
          {settings}
        </section>
        <section aria-labelledby={previewId} className="ui-panel">
          <h2 id={previewId}>Sheet preview</h2>
          {preview}
        </section>
      </div>
    </Page>
  );
}

export function StepIndicator({ steps, currentStep }: {
  steps: readonly string[];
  currentStep?: number;
}) {
  return (
    <ol aria-label="Steps" className="ui-steps">
      {steps.map((label, index) => (
        <li key={label} aria-current={currentStep === index ? "step" : undefined}>{label}</li>
      ))}
    </ol>
  );
}

export function StepFlow({ steps, currentStep, children, ...heading }: PageProps & {
  steps?: readonly string[];
  currentStep?: number;
}) {
  return (
    <div className="ui-centered">
      <Page {...heading}>
        {steps && steps.length > 1 && (
          <StepIndicator steps={steps} currentStep={currentStep} />
        )}
        <div className="ui-panel">{children}</div>
      </Page>
    </div>
  );
}
