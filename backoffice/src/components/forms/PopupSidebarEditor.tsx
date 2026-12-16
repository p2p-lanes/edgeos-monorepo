import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react"
import { type ReactNode, useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export const SIDEBAR_LINK_ICON_OPTIONS = [
  { key: "house", label: "House" },
  { key: "calendar", label: "Calendar" },
  { key: "map-pin", label: "Map pin" },
  { key: "link", label: "Link" },
] as const

export type SidebarLinkIcon = (typeof SIDEBAR_LINK_ICON_OPTIONS)[number]["key"]

export interface SidebarLink {
  id: string
  label: string
  url: string
  icon?: SidebarLinkIcon | null
}

const LINK_LABEL_MAX = 80
const LINK_URL_MAX = 2048

export const normalizeSidebarLink = (link: SidebarLink): SidebarLink => ({
  ...link,
  label: link.label.trim(),
  url: link.url.trim(),
})

export function validateSidebarLink(link: SidebarLink): {
  label?: string
  url?: string
} {
  const errors: { label?: string; url?: string } = {}
  const label = link.label.trim()
  if (!label) errors.label = "Enter a link name."
  else if (label.length > LINK_LABEL_MAX)
    errors.label = `Link name must be ${LINK_LABEL_MAX} characters or fewer.`

  const url = link.url.trim()
  if (!url) errors.url = "Enter a URL."
  else if (url.length > LINK_URL_MAX)
    errors.url = `URL must be ${LINK_URL_MAX} characters or fewer.`
  // biome-ignore lint/suspicious/noControlCharactersInRegex: rejects control characters
  else if (/[\s\\\u0000-\u001f\u007f-\u009f]/.test(url))
    errors.url = "URL can't contain spaces or backslashes."
  else {
    const authority = /^https:\/\/([^/?#]+)/i.exec(url)?.[1]
    let parsed: URL | null = null
    try {
      parsed = new URL(url)
    } catch {
      parsed = null
    }
    if (!authority || !parsed?.hostname)
      errors.url = "Enter a full URL starting with https://."
    else if (authority.includes("@"))
      errors.url = "URL can't include a username or password."
  }
  return errors
}

export function hasInvalidSidebarLinks(config: PopupSidebarConfig | null) {
  return (
    config?.layout.some(
      (block) =>
        block.type === "section" &&
        block.links.some((link) => {
          const { label, url } = validateSidebarLink(link)
          return Boolean(label || url)
        }),
    ) ?? false
  )
}

export function normalizeSidebarConfigLinks(
  config: PopupSidebarConfig,
): PopupSidebarConfig {
  return {
    ...config,
    layout: config.layout.map((block) =>
      block.type === "section"
        ? { ...block, links: block.links.map(normalizeSidebarLink) }
        : block,
    ),
  }
}

export type SidebarResourceKey =
  | "home"
  | "application"
  | "passes"
  | "orders"
  | "checkouts"
  | "directory"
  | "events"
  | "agentic_access"
  | "referrals"
  | "groups"

export interface SidebarSectionBlock {
  id: string
  type: "section"
  title?: string
  group?: "commerce" | "checkouts" | "community"
  items: SidebarResourceKey[]
  links: SidebarLink[]
}

export interface SidebarItemBlock {
  id: string
  type: "item"
  resource: SidebarResourceKey
}

export type SidebarLayoutBlock = SidebarSectionBlock | SidebarItemBlock

export interface PopupSidebarConfig {
  [key: string]: unknown
  layout: SidebarLayoutBlock[]
  hidden_items: string[]
}

export const SIDEBAR_RESOURCE_OPTIONS: {
  key: SidebarResourceKey
  label: string
}[] = [
  { key: "home", label: "Home" },
  { key: "application", label: "Application" },
  { key: "passes", label: "Passes" },
  { key: "orders", label: "Payments" },
  { key: "checkouts", label: "Checkout options" },
  { key: "directory", label: "Directory" },
  { key: "events", label: "Event calendar" },
  { key: "agentic_access", label: "Agentic access" },
  { key: "referrals", label: "Referrals" },
  { key: "groups", label: "Groups" },
]

const EVENT_SUBITEMS = [
  { key: "tracks", label: "Tracks" },
  { key: "venues", label: "Venues" },
] as const

const defaultBlock = (
  id: string,
  group: "commerce" | "checkouts" | "community",
  items: SidebarResourceKey[],
): SidebarSectionBlock => ({
  id,
  type: "section",
  group,
  items,
  links: [],
})

const SECTION_LABELS: Record<
  NonNullable<SidebarSectionBlock["group"]>,
  string
> = {
  commerce: "General",
  checkouts: "Commerce",
  community: "Community",
}

export const DEFAULT_POPUP_SIDEBAR_CONFIG: PopupSidebarConfig = {
  layout: [
    defaultBlock("general", "commerce", [
      "home",
      "application",
      "passes",
      "orders",
    ]),
    defaultBlock("commerce", "checkouts", ["checkouts"]),
    defaultBlock("community", "community", [
      "directory",
      "events",
      "agentic_access",
      "referrals",
      "groups",
    ]),
  ],
  hidden_items: [],
}

const emptyLink = (): SidebarLink => ({
  id: crypto.randomUUID(),
  label: "",
  url: "",
})

function IconSelect({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string
  value: SidebarLinkIcon | null | undefined
  disabled: boolean
  onChange: (icon: SidebarLinkIcon | null) => void
}) {
  return (
    <select
      aria-label={label}
      className="h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50"
      value={value ?? ""}
      disabled={disabled}
      onChange={(event) =>
        onChange((event.target.value || null) as SidebarLinkIcon | null)
      }
    >
      <option value="">No icon</option>
      {SIDEBAR_LINK_ICON_OPTIONS.map((option) => (
        <option key={option.key} value={option.key}>
          {option.label}
        </option>
      ))}
    </select>
  )
}

function LinkFields({
  idPrefix,
  groupLabel,
  labelAria,
  urlAria,
  iconAria,
  link,
  errors,
  disabled,
  onChange,
  children,
}: {
  idPrefix: string
  groupLabel?: string
  labelAria: string
  urlAria: string
  iconAria: string
  link: SidebarLink
  errors: { label?: string; url?: string }
  disabled: boolean
  onChange: (patch: Partial<SidebarLink>) => void
  children: ReactNode
}) {
  return (
    <fieldset aria-label={groupLabel} className="min-w-0 space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          aria-label={labelAria}
          placeholder="Link name"
          className="w-40"
          value={link.label}
          disabled={disabled}
          aria-invalid={errors.label ? true : undefined}
          aria-describedby={
            errors.label ? `${idPrefix}-label-error` : undefined
          }
          onChange={(event) => onChange({ label: event.target.value })}
        />
        <Input
          inputMode="url"
          aria-label={urlAria}
          placeholder="https://"
          className="w-64"
          value={link.url}
          disabled={disabled}
          aria-invalid={errors.url ? true : undefined}
          aria-describedby={errors.url ? `${idPrefix}-url-error` : undefined}
          onChange={(event) => onChange({ url: event.target.value })}
        />
        <IconSelect
          label={iconAria}
          value={link.icon}
          disabled={disabled}
          onChange={(icon) => onChange({ icon })}
        />
        {children}
      </div>
      {errors.label && (
        <p
          id={`${idPrefix}-label-error`}
          role="alert"
          className="text-sm text-destructive"
        >
          {errors.label}
        </p>
      )}
      {errors.url && (
        <p
          id={`${idPrefix}-url-error`}
          role="alert"
          className="text-sm text-destructive"
        >
          {errors.url}
        </p>
      )}
    </fieldset>
  )
}

export function PopupSidebarEditor({
  value,
  onChange,
  disabled,
}: {
  value: PopupSidebarConfig | null
  onChange: (value: PopupSidebarConfig) => void
  disabled: boolean
}) {
  const [linkDrafts, setLinkDrafts] = useState<Record<string, SidebarLink>>({})
  const [draftAttempted, setDraftAttempted] = useState<Record<string, boolean>>(
    {},
  )
  const layout = value?.layout ?? DEFAULT_POPUP_SIDEBAR_CONFIG.layout
  const hiddenItems = value?.hidden_items ?? []
  const assignedResources = new Set(
    layout.flatMap((block) =>
      block.type === "section" ? block.items : [block.resource],
    ),
  )

  const updateConfig = (next: Partial<PopupSidebarConfig>) =>
    onChange({
      ...(value ?? DEFAULT_POPUP_SIDEBAR_CONFIG),
      layout,
      hidden_items: hiddenItems,
      ...next,
    })

  const updateLayout = (next: SidebarLayoutBlock[]) =>
    updateConfig({ layout: next })

  const updateSection = (index: number, update: Partial<SidebarSectionBlock>) =>
    updateLayout(
      layout.map((block, current) =>
        current === index && block.type === "section"
          ? { ...block, ...update }
          : block,
      ),
    )

  const moveBlock = (index: number, offset: number) => {
    const next = [...layout]
    const target = index + offset
    if (target < 0 || target >= next.length) return
    ;[next[index], next[target]] = [next[target], next[index]]
    updateLayout(next)
  }

  const renderEventSubitems = () => (
    <div className="ml-4 space-y-1 border-l pl-3">
      {EVENT_SUBITEMS.map((subitem) => (
        <label
          key={subitem.key}
          className="flex items-center gap-2 text-sm text-muted-foreground"
        >
          <input
            type="checkbox"
            checked={!hiddenItems.includes(subitem.key)}
            disabled={disabled}
            onChange={(event) =>
              updateConfig({
                hidden_items: event.target.checked
                  ? hiddenItems.filter((hidden) => hidden !== subitem.key)
                  : [...hiddenItems, subitem.key],
              })
            }
          />
          {subitem.label}
        </label>
      ))}
    </div>
  )

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Add menu options to sections or leave them at the top level. Drag the
        sections and options into the order you want.
      </p>
      <ol className="space-y-3">
        {layout.map((block, index) => (
          <li key={block.id} className="space-y-3 rounded-lg border p-4">
            <div className="flex items-center gap-2">
              {block.type === "section" ? (
                <Input
                  aria-label="Section title"
                  placeholder="Section title"
                  value={
                    block.title ??
                    (block.group ? SECTION_LABELS[block.group] : "")
                  }
                  disabled={disabled}
                  onChange={(event) =>
                    updateSection(index, { title: event.target.value })
                  }
                />
              ) : (
                <span className="flex-1 text-sm font-medium">
                  {SIDEBAR_RESOURCE_OPTIONS.find(
                    (option) => option.key === block.resource,
                  )?.label ?? block.resource}
                </span>
              )}
              <Button
                type="button"
                variant="outline"
                size="icon"
                aria-label={`Move ${block.type === "section" ? block.title : block.resource} up`}
                disabled={disabled || index === 0}
                onClick={() => moveBlock(index, -1)}
              >
                <ArrowUp className="h-4 w-4" />
              </Button>
              <Button
                type="button"
                variant="outline"
                size="icon"
                aria-label={`Move ${block.type === "section" ? block.title : block.resource} down`}
                disabled={disabled || index === layout.length - 1}
                onClick={() => moveBlock(index, 1)}
              >
                <ArrowDown className="h-4 w-4" />
              </Button>
              {block.type === "item" && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Return ${block.resource} to a section`}
                  disabled={disabled}
                  onClick={() =>
                    updateLayout(
                      layout.filter((_, current) => current !== index),
                    )
                  }
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
              {block.type === "section" && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Delete ${block.title ?? "untitled"} section`}
                  disabled={disabled}
                  onClick={() =>
                    updateLayout(
                      layout.filter((_, current) => current !== index),
                    )
                  }
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
            </div>
            {block.type === "item" && block.resource === "events" && (
              <div className="pt-2">{renderEventSubitems()}</div>
            )}

            {block.type === "section" && (
              <div className="space-y-3">
                <div className="space-y-2">
                  {block.items.map((item, itemIndex) => {
                    const option = SIDEBAR_RESOURCE_OPTIONS.find(
                      (candidate) => candidate.key === item,
                    )
                    return (
                      <div key={item} className="space-y-1 border-b pb-2">
                        <div className="flex items-center gap-2 text-sm">
                          <span className="flex-1">
                            {option?.label ?? item}
                          </span>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={`Move ${option?.label ?? item} up`}
                            disabled={disabled || itemIndex === 0}
                            onClick={() => {
                              const items = [...block.items]
                              ;[items[itemIndex - 1], items[itemIndex]] = [
                                items[itemIndex],
                                items[itemIndex - 1],
                              ]
                              updateSection(index, { items })
                            }}
                          >
                            <ArrowUp className="h-4 w-4" />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={`Move ${option?.label ?? item} down`}
                            disabled={
                              disabled || itemIndex === block.items.length - 1
                            }
                            onClick={() => {
                              const items = [...block.items]
                              ;[items[itemIndex], items[itemIndex + 1]] = [
                                items[itemIndex + 1],
                                items[itemIndex],
                              ]
                              updateSection(index, { items })
                            }}
                          >
                            <ArrowDown className="h-4 w-4" />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={`Remove ${option?.label ?? item} from section`}
                            disabled={disabled}
                            onClick={() =>
                              updateSection(index, {
                                items: block.items.filter(
                                  (current) => current !== item,
                                ),
                              })
                            }
                          >
                            <Trash2 className="h-4 w-4" />
                          </Button>
                        </div>
                        {item === "events" && renderEventSubitems()}
                      </div>
                    )
                  })}
                </div>

                <div className="flex flex-wrap gap-2">
                  {SIDEBAR_RESOURCE_OPTIONS.filter(
                    (option) => !assignedResources.has(option.key),
                  ).map((option) => (
                    <Button
                      key={option.key}
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={disabled}
                      onClick={() =>
                        updateSection(index, {
                          items: [...block.items, option.key],
                        })
                      }
                    >
                      <Plus className="mr-1 h-3 w-3" /> {option.label}
                    </Button>
                  ))}
                </div>

                {block.links.map((link, linkIndex) => {
                  const name = link.label.trim() || `link ${linkIndex + 1}`
                  const updateLink = (patch: Partial<SidebarLink>) =>
                    updateSection(index, {
                      links: block.links.map((item) =>
                        item.id === link.id ? { ...item, ...patch } : item,
                      ),
                    })
                  const moveLink = (offset: number) => {
                    const links = [...block.links]
                    const target = linkIndex + offset
                    ;[links[linkIndex], links[target]] = [
                      links[target],
                      links[linkIndex],
                    ]
                    updateSection(index, { links })
                  }
                  return (
                    <LinkFields
                      key={link.id}
                      idPrefix={link.id}
                      groupLabel={`External link ${name}`}
                      labelAria={`Link name for ${name}`}
                      urlAria={`Link URL for ${name}`}
                      iconAria={`Icon for ${name}`}
                      link={link}
                      errors={validateSidebarLink(link)}
                      disabled={disabled}
                      onChange={updateLink}
                    >
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label={`Move ${name} up`}
                        disabled={disabled || linkIndex === 0}
                        onClick={() => moveLink(-1)}
                      >
                        <ArrowUp className="h-4 w-4" />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label={`Move ${name} down`}
                        disabled={
                          disabled || linkIndex === block.links.length - 1
                        }
                        onClick={() => moveLink(1)}
                      >
                        <ArrowDown className="h-4 w-4" />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label={`Delete ${name}`}
                        disabled={disabled}
                        onClick={() =>
                          updateSection(index, {
                            links: block.links.filter(
                              (item) => item.id !== link.id,
                            ),
                          })
                        }
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </LinkFields>
                  )
                })}
                {(() => {
                  const draft = linkDrafts[block.id] ?? emptyLink()
                  return (
                    <LinkFields
                      idPrefix={`${block.id}-new`}
                      labelAria="New link name"
                      urlAria="New link URL"
                      iconAria="New link icon"
                      link={draft}
                      errors={
                        draftAttempted[block.id]
                          ? validateSidebarLink(draft)
                          : {}
                      }
                      disabled={disabled}
                      onChange={(patch) =>
                        setLinkDrafts((drafts) => ({
                          ...drafts,
                          [block.id]: { ...draft, ...patch },
                        }))
                      }
                    >
                      <Button
                        type="button"
                        variant="outline"
                        disabled={disabled}
                        onClick={() => {
                          const { label, url } = validateSidebarLink(draft)
                          if (label || url) {
                            setDraftAttempted((attempted) => ({
                              ...attempted,
                              [block.id]: true,
                            }))
                            return
                          }
                          updateSection(index, {
                            links: [
                              ...block.links,
                              normalizeSidebarLink(draft),
                            ],
                          })
                          setLinkDrafts((drafts) => ({
                            ...drafts,
                            [block.id]: emptyLink(),
                          }))
                          setDraftAttempted((attempted) => ({
                            ...attempted,
                            [block.id]: false,
                          }))
                        }}
                      >
                        Add link
                      </Button>
                    </LinkFields>
                  )
                })()}
              </div>
            )}
          </li>
        ))}
      </ol>

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          disabled={disabled}
          onClick={() =>
            updateLayout([
              ...layout,
              {
                id: `custom-${crypto.randomUUID()}`,
                type: "section",
                title: "New section",
                items: [],
                links: [],
              },
            ])
          }
        >
          <Plus className="mr-2 h-4 w-4" /> Add section
        </Button>
        {SIDEBAR_RESOURCE_OPTIONS.filter(
          (option) => !assignedResources.has(option.key),
        ).map((option) => (
          <Button
            key={option.key}
            type="button"
            variant="outline"
            disabled={disabled}
            onClick={() =>
              updateLayout([
                ...layout,
                {
                  id: `item-${option.key}`,
                  type: "item",
                  resource: option.key,
                },
              ])
            }
          >
            <Plus className="mr-2 h-4 w-4" /> Add {option.label} at top level
          </Button>
        ))}
        {value && (
          <Button
            type="button"
            variant="ghost"
            disabled={disabled}
            onClick={() => onChange(DEFAULT_POPUP_SIDEBAR_CONFIG)}
          >
            Use default navigation
          </Button>
        )}
      </div>
    </div>
  )
}
