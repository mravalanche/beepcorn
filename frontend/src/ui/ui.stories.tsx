// SPDX-License-Identifier: AGPL-3.0-only
import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState, type ComponentType } from "react";
import { ThemePicker, ThemeProvider, type Theme } from "../theme";
import {
  ActivityList,
  ActivityRow,
  AppShell,
  Button,
  CheckboxField,
  CollectionPage,
  Dialog,
  Feedback,
  Loading,
  MediaCard,
  MediaGrid,
  Page,
  PrintWorkspace,
  SearchFilters,
  SelectField,
  StatusLabel,
  StepFlow,
  TextField,
  Toast,
} from ".";

const meta = { title: "Shared/Patterns" } satisfies Meta;
export default meta;
type Story = StoryObj<typeof meta>;

function themed(Example: ComponentType, theme: Theme): Story {
  return {
    render: () => (
      <ThemeProvider initialPreference={theme}>
        <Example />
      </ThemeProvider>
    ),
  };
}

function ControlExamples() {
  const [dialogOpen, setDialog] = useState(false);
  const [saved, setSaved] = useState(true);
  return (
    <AppShell activePath="/settings" tools={<ThemePicker />}>
      <Page title="Settings">
        <TextField label="Destination name" defaultValue="Living room" hint="Shown in reader settings." />
        <TextField label="Server" defaultValue="Unverified address" error="Enter a valid server URL." />
        <SelectField label="Reader role" defaultValue="both">
          <option value="both">Playback and programming</option>
          <option value="playback">Playback only</option>
          <option value="programming">Programming only</option>
        </SelectField>
        <CheckboxField label="Resume films" />
        <div className="ui-page-actions">
          <Button>Save</Button>
          <Button variant="secondary">Test connection</Button>
          <Button variant="quiet">Cancel</Button>
          <Button variant="danger" onClick={() => setDialog(true)}>Remove reader</Button>
          <Button disabled>Pair</Button>
        </div>
        <div className="ui-page-actions">
          <StatusLabel tone="ready">Ready</StatusLabel>
          <StatusLabel tone="pending">Needs pairing</StatusLabel>
          <StatusLabel tone="error">Connection failed</StatusLabel>
        </div>
        <Loading label="Loading readers" />
        {saved && <Toast tone="ready" onDismiss={() => setSaved(false)}>Reader saved.</Toast>}
        <Dialog title="Remove reader?" open={dialogOpen} onClose={() => setDialog(false)}>
          <p>Cards linked to the reader will need to be paired again.</p>
        </Dialog>
      </Page>
    </AppShell>
  );
}

function CollectionExample() {
  return (
    <AppShell activePath="/" tools={<ThemePicker />}>
      <CollectionPage
        title="My cards"
        actions={<Button>New card</Button>}
        filters={(
          <SearchFilters
            label="Card filters"
            search={<TextField type="search" label="Search cards" />}
            filters={(
              <SelectField label="Status">
                <option>All statuses</option>
                <option>Ready</option>
                <option>Needs pairing</option>
              </SelectField>
            )}
          />
        )}
      >
        <MediaGrid>
          <MediaCard title="Orbit" href="/cards/1" status={{ label: "Ready", tone: "ready" }} />
          <MediaCard title="Blue deep" href="/cards/2" status={{ label: "Ready", tone: "ready" }} />
          <MediaCard title="Marmalade" href="/cards/3" status={{ label: "Needs pairing", tone: "pending" }} />
          <MediaCard title="High road" href="/cards/4" status={{ label: "Needs pairing", tone: "pending" }} />
        </MediaGrid>
      </CollectionPage>
    </AppShell>
  );
}

function SignInExample() {
  return (
    <AppShell activePath="/sign-in" showNavigation={false}>
      <StepFlow title="Sign in">
        <TextField label="Password" type="password" autoComplete="current-password" />
        <Button>Sign in</Button>
      </StepFlow>
    </AppShell>
  );
}

function PrintExample() {
  return (
    <AppShell activePath="/print">
      <PrintWorkspace
        title="Print"
        settings={<SelectField label="Paper size"><option>A4</option><option>Letter</option></SelectField>}
        preview={<Feedback>No cards selected.</Feedback>}
      />
    </AppShell>
  );
}

function ActivityExample() {
  return (
    <AppShell activePath="/activity">
      <Page title="Recent activity">
        <ActivityList>
          <ActivityRow
            title="Card saved"
            timestamp="2026-12-26T19:30:00Z"
            timeLabel="19:30"
            status={{ label: "Ready", tone: "ready" }}
          />
        </ActivityList>
      </Page>
    </AppShell>
  );
}

export const LightControls = themed(ControlExamples, "light");
export const DarkControls = themed(ControlExamples, "dark");
export const LightCollection = themed(CollectionExample, "light");
export const DarkCollection = themed(CollectionExample, "dark");
export const LightSignIn = themed(SignInExample, "light");
export const DarkSignIn = themed(SignInExample, "dark");
export const LightPrintWorkspace = themed(PrintExample, "light");
export const DarkPrintWorkspace = themed(PrintExample, "dark");
export const LightActivity = themed(ActivityExample, "light");
export const DarkActivity = themed(ActivityExample, "dark");
