# Components

Every component of `openuiLibrary` (82) and `openuiChatLibrary` (84, 86 names in all) and the
Gradio components that draw it, measured by `docs/make_components.py` over the gallery programs.
Parts drawn inside their parent (a `Series` in its chart) list the parent's components.

## Layout

| OpenUI | Gradio |
|---|---|
| `Stack` | `gr.Column`, `gr.Row` |
| `Tabs` | `gr.Column`, `gr.Radio` |
| `TabItem` | drawn by its parent |
| `Accordion` | `gr.Accordion` |
| `AccordionItem` | drawn by its parent |
| `Steps` | `gr.Markdown` |
| `StepsItem` | drawn by its parent |
| `Carousel` | `gr.Column`, `gr.Row` |
| `Separator` | `gr.HTML` |
| `Modal` | `gr.Button`, `gr.Column`, `gr.Markdown`, `gr.Row` |

## Content

| OpenUI | Gradio |
|---|---|
| `Card` | `gr.Column`, `gr.Markdown` |
| `CardHeader` | `gr.Markdown` |
| `TextContent` | `gr.Markdown` |
| `MarkDownRenderer` | `gr.Column`, `gr.Markdown` |
| `Callout` | `gr.Markdown` |
| `TextCallout` | `gr.Markdown` |
| `Image` | `gr.Markdown` |
| `ImageBlock` | `gr.Markdown` |
| `ImageGallery` | `gr.Gallery` |
| `CodeBlock` | `gr.Code` |
| `InlineHeader` | `gr.Markdown` |

## Tables

| OpenUI | Gradio |
|---|---|
| `Table` | `gr.Dataframe` |
| `Col` | drawn by its parent |
| `EditableTable` | `gr.Button`, `gr.Column`, `gr.Dataframe` |

## Charts (2D)

| OpenUI | Gradio |
|---|---|
| `BarChart` | `gr.BarPlot`, `gr.Plot` |
| `LineChart` | `gr.LinePlot`, `gr.Plot` |
| `AreaChart` | `gr.Plot` |
| `RadarChart` | `gr.Plot` |
| `HorizontalBarChart` | `gr.Plot` |
| `Series` | drawn by its parent |

## Charts (1D)

| OpenUI | Gradio |
|---|---|
| `PieChart` | `gr.Plot` |
| `RadialChart` | `gr.Plot` |
| `SingleStackedBarChart` | `gr.Plot` |
| `Slice` | `gr.Plot` |

## Charts (Scatter)

| OpenUI | Gradio |
|---|---|
| `ScatterChart` | `gr.Plot` |
| `ScatterSeries` | drawn by its parent |
| `Point` | drawn by its parent |

## Forms

| OpenUI | Gradio |
|---|---|
| `Form` | `gr.Column` |
| `FormControl` | `gr.Column`, `gr.Form` |
| `Label` | `gr.Markdown` |
| `Input` | `gr.Textbox` |
| `TextArea` | `gr.Textbox` |
| `Select` | `gr.Dropdown` |
| `SelectItem` | drawn by its parent |
| `DatePicker` | `gr.DateTime` |
| `Slider` | `gr.Slider` |
| `CheckBoxGroup` | `gr.CheckboxGroup` |
| `CheckBoxItem` | drawn by its parent |
| `RadioGroup` | `gr.Radio` |
| `RadioItem` | drawn by its parent |
| `SwitchGroup` | `gr.Checkbox`, `gr.Column`, `gr.Form`, `gr.Markdown` |
| `SwitchItem` | drawn by its parent |
| `Chips` | `gr.CheckboxGroup` |
| `ChipItem` | drawn by its parent |
| `OptionCards` | `gr.Radio` |
| `OptionCard` | drawn by its parent |

## Buttons

| OpenUI | Gradio |
|---|---|
| `Button` | `gr.Button` |
| `Buttons` | `gr.Row` |
| `IconButton` | `gr.Button` |

## Data Display

| OpenUI | Gradio |
|---|---|
| `TagBlock` | `gr.HighlightedText` |
| `Tag` | `gr.HighlightedText` |
| `Icon` | drawn by its parent |
| `EntityList` | `gr.Dataframe` |
| `ListBlock` | `gr.Button`, `gr.Column`, `gr.Markdown`, `gr.Row` |
| `ListItem` | drawn by its parent |

## Cards

| OpenUI | Gradio |
|---|---|
| `SnippetCardBlock` | `gr.Column`, `gr.Markdown`, `gr.Row` |
| `SnippetCardItem` | drawn by its parent |
| `OverviewCardBlock` | `gr.Column`, `gr.Markdown`, `gr.Row` |
| `OverviewCardItem` | drawn by its parent |
| `ContextCardBlock` | `gr.Button`, `gr.Column`, `gr.Markdown`, `gr.Row` |
| `ContextCardItem` | drawn by its parent |
| `CompositeCardBlock` | `gr.Button`, `gr.Column`, `gr.Markdown`, `gr.Row` |
| `CompositeCardItem` | drawn by its parent |
| `VisualCardBlock` | `gr.Column`, `gr.Markdown`, `gr.Row` |
| `VisualCardItem` | drawn by its parent |
| `Text` | drawn by its parent |
| `BoldText` | drawn by its parent |
| `IconText` | drawn by its parent |
| `ImageText` | drawn by its parent |
| `ImageTextLarge` | drawn by its parent |
| `MetricIndicatorInline` | drawn by its parent |
| `MetricIndicatorWithStrikethrough` | drawn by its parent |

## Chat library

| OpenUI | Gradio |
|---|---|
| `Card` (chat) | `gr.Column`, `gr.Markdown` |
| `FollowUpBlock` | `gr.Button`, `gr.Row` |
| `FollowUpItem` | drawn by its parent |
| `SectionBlock` | `gr.Accordion` |
| `SectionItem` | drawn by its parent |
