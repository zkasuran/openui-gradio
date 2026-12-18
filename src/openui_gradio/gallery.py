# SPDX-License-Identifier: MIT
"""A gallery of OpenUI Lang programs that together use every component of both official libraries.

The Space shows them in its Gallery tab, the tests render each one and check that the 86 component
names are all drawn, and ``docs/components.md`` is generated from them. Image URLs point at
picsum.photos, which the browser loads directly.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Example:
    title: str
    program: str
    library: str = "standard"  # "standard" (openuiLibrary) or "chat" (openuiChatLibrary)


GALLERY: tuple[Example, ...] = (
    Example(
        "Stack, Card, CardHeader and Separator",
        r"""
root = Stack([head, row, Separator(), foot])
head = CardHeader("Layout", "Stack and Card take direction, gap, align, justify and wrap")
row = Stack([raised, sunk, clear], "row", "m", "stretch", "between", true)
raised = Card([CardHeader("Card", "variant card"), TextContent("A raised container.")])
sunk = Card([CardHeader("Sunk", "variant sunk"), TextContent("An inset background.")], "sunk")
clear = Card([CardHeader("Clear", "variant clear"), TextContent("No border, no fill.")], "clear")
foot = TextContent("Separator draws the line above.", "small")
""",
    ),
    Example(
        "Tabs, Accordion and Steps",
        r"""
root = Stack([tabs, faq, brew])
tabs = Tabs([plan, diet])
plan = TabItem("plan", "Training", [TextContent("Three full body sessions a week, 45 minutes each.")])
diet = TabItem("diet", "Food", [TextContent("Protein at every meal, water before coffee.")])
faq = Accordion([q1, q2])
q1 = AccordionItem("q1", "What is OpenUI Lang?", [TextContent("A compact language a model writes to describe an interface.")])
q2 = AccordionItem("q2", "Does it stream?", [TextContent("Each statement draws as soon as it is complete.")])
brew = Steps([StepsItem("Heat", "Bring 250 ml of water to 94 °C."), StepsItem("Bloom", "Pour 50 ml and wait 30 seconds."), StepsItem("Pour", "Add the rest in slow circles over two minutes.")])
""",
    ),
    Example(
        "Carousel",
        r"""
root = Stack([CardHeader("Weekend in Kansai"), trips])
trips = Carousel([[CardHeader("Kyoto", "Temples and tea houses"), TextContent("Day 1")], [CardHeader("Osaka", "Street food"), TextContent("Day 2")], [CardHeader("Nara", "The deer park"), TextContent("Day 3")]], "card")
""",
    ),
    Example(
        "TextContent, MarkDownRenderer, InlineHeader, Label and CodeBlock",
        r"""
root = Stack([InlineHeader("Content", "Text, Markdown and code"), TextContent("Large heavy text", "large-heavy"), TextContent("Body text with **Markdown** inside."), md, Label("A label"), code])
md = MarkDownRenderer("### Markdown\n- lists and `code`\n- [links](https://www.openui.com)\n\n| a | b |\n|---|---|\n| 1 | 2 |", "card")
code = CodeBlock("python", "import openui_gradio as og\n\nog.Chat().launch(css=og.CSS)")
""",
    ),
    Example(
        "Callout and TextCallout",
        r"""
root = Stack([Callout("success", "Saved", "Your changes are stored."), Callout("warning", "Heads up", "The free quota resets at midnight UTC."), TextCallout("info", "Tip", "Press Enter to send."), TextCallout("danger", "Declined", "The card was declined. Try another one.")])
""",
    ),
    Example(
        "Image, ImageBlock and ImageGallery",
        r"""
root = Stack([row, gallery])
row = Stack([Image("A mountain lake", "https://picsum.photos/seed/lake/480/300"), ImageBlock("https://picsum.photos/seed/forest/480/300", "A forest path")], "row")
gallery = ImageGallery([{src: "https://picsum.photos/seed/a/400/300", alt: "Coast", details: "Day 1"}, {src: "https://picsum.photos/seed/b/400/300", alt: "Harbour", details: "Day 2"}, {src: "https://picsum.photos/seed/c/400/300", alt: "Old town", details: "Day 3"}])
""",
    ),
    Example(
        "Table and Col",
        r"""
root = Stack([CardHeader("Largest cities in India"), cities])
cities = Table([Col("City", ["Mumbai", "Delhi", "Bengaluru", "Hyderabad"]), Col("Population (millions)", [20.7, 16.8, 13.2, 10.5], "number"), Col("State", ["Maharashtra", "Delhi", "Karnataka", "Telangana"])])
""",
    ),
    Example(
        "EditableTable",
        r"""
root = Stack([CardHeader("Pantry", "Edit a cell, then save"), stock])
stock = EditableTable("pantry", [{type: "text", key: "item", header: "Item"}, {type: "number", key: "qty", header: "Quantity"}, {type: "date-single", key: "best", header: "Best before"}], [{id: "rice", values: ["Rice", 12, "2027-03-01"]}, {id: "dal", values: ["Lentils", 4, "2027-01-15"]}])
""",
    ),
    Example(
        "BarChart, HorizontalBarChart and Series",
        r"""
root = Stack([grouped, stacked, flat])
grouped = BarChart(["Jan", "Feb", "Mar", "Apr"], [Series("2025", [120, 135, 150, 170]), Series("2026", [140, 160, 175, 210])], "grouped", "Month", "Revenue (k$)")
stacked = BarChart(["Mon", "Tue", "Wed"], [Series("Web", [30, 42, 38]), Series("App", [20, 25, 31])], "stacked")
flat = HorizontalBarChart(["Python", "TypeScript", "Go"], [Series("Developers (k)", [940, 780, 310])])
""",
    ),
    Example(
        "LineChart and AreaChart",
        r"""
root = Stack([line, smooth, area])
line = LineChart(["W1", "W2", "W3", "W4", "W5"], [Series("Sign-ups", [120, 180, 160, 240, 300])], "linear", "Week", "Users")
smooth = LineChart(["W1", "W2", "W3", "W4", "W5"], [Series("p50 ms", [210, 190, 230, 180, 170]), Series("p95 ms", [480, 420, 510, 390, 360])], "natural")
area = AreaChart(["Q1", "Q2", "Q3", "Q4"], [Series("Stocks", [60, 62, 65, 61]), Series("Bonds", [30, 29, 27, 30])], "linear")
""",
    ),
    Example(
        "RadarChart",
        r"""
root = Stack([CardHeader("Phones compared"), RadarChart(["Battery", "Camera", "Screen", "Speed", "Price"], [Series("Pixel 11", [8, 9, 8, 8, 7]), Series("Galaxy S27", [9, 8, 9, 9, 5])])])
""",
    ),
    Example(
        "PieChart, RadialChart, SingleStackedBarChart and Slice",
        r"""
root = Stack([pies, budget, Slice("Savings", 20)])
pies = Stack([PieChart(["Rent", "Food", "Travel", "Other"], [45, 25, 15, 15], "donut"), RadialChart(["Water", "Sleep", "Steps"], [80, 65, 90])], "row")
budget = SingleStackedBarChart(["Stocks", "Bonds", "Cash"], [60, 30, 10])
""",
    ),
    Example(
        "ScatterChart, ScatterSeries and Point",
        r"""
root = Stack([ScatterChart([ScatterSeries("Laptops", [Point(1.2, 900), Point(1.4, 1200), Point(1.9, 1500)]), ScatterSeries("Tablets", [Point(0.5, 400), Point(0.7, 650)])], "Weight (kg)", "Price ($)")])
""",
    ),
    Example(
        "Form, FormControl, Input, TextArea, Select, DatePicker and Buttons",
        r"""
root = Stack([CardHeader("Book a table"), booking])
booking = Form("booking", Buttons([Button("Book", Action([@ToAssistant("Book the table")]), "primary"), Button("Clear", Action([@Reset($guests)]), "secondary")]), [name, email, guests, day, notes])
name = FormControl("Name", Input("name", "Your name", "text", {required: true, minLength: 2}))
email = FormControl("Email", Input("email", "you@example.com", "email", {required: true, email: true}), "We send the confirmation here")
guests = FormControl("Guests", Select("guests", [SelectItem("2", "Two"), SelectItem("4", "Four"), SelectItem("6", "Six")], "How many?", {required: true}, $guests))
day = FormControl("Date", DatePicker("date", "single", {required: true}))
notes = FormControl("Notes", TextArea("notes", "Allergies, a birthday, a quiet corner", 3))
$guests = "2"
""",
    ),
    Example(
        "Slider, CheckBoxGroup, RadioGroup and SwitchGroup",
        r"""
root = Stack([prefs])
prefs = Form("prefs", Buttons([Button("Save", Action([@ToAssistant("Save my preferences")]))]), [budget, topics, plan, alerts])
budget = FormControl("Budget", Slider("budget", "continuous", 0, 2000, 50, [800], "Monthly budget ($)"))
topics = FormControl("Topics", CheckBoxGroup("topics", [CheckBoxItem("Orders", "Shipping and delivery", "orders", true), CheckBoxItem("Offers", "Sales and coupons", "offers")]))
plan = FormControl("Plan", RadioGroup("plan", [RadioItem("Monthly", "Cancel any time", "monthly"), RadioItem("Yearly", "Two months free", "yearly")], "monthly"))
alerts = FormControl("Alerts", SwitchGroup("alerts", [SwitchItem("Email", "A daily summary", "email", true), SwitchItem("Push", "Only urgent items", "push")], "card"))
""",
    ),
    Example(
        "Chips, ChipItem, OptionCards and OptionCard",
        r"""
root = Stack([choose])
choose = Form("trip", Buttons([Button("Find trips", Action([@ToAssistant("Find trips")]))]), [mood, kind])
mood = FormControl("Mood", Chips("mood", "multiple", [ChipItem("beach", "Beach", Icon("sun")), ChipItem("hike", "Hiking", Icon("mountain")), ChipItem("food", "Food", Icon("utensils"))], {required: true}, ["beach"]))
kind = FormControl("Stay", OptionCards("stay", "single", [OptionCard("hotel", "Hotel", "Breakfast included", Icon("building")), OptionCard("cabin", "Cabin", "Quiet and remote", Icon("trees"))]))
""",
    ),
    Example(
        "Button, Buttons, IconButton and Icon",
        r"""
$count = 0
root = Stack([CardHeader("Actions", "Buttons run the program's actions"), TextContent("Pressed " + $count + " times"), row])
row = Buttons([Button("Add one", Action([@Set($count, $count + 1)]), "primary"), Button("Reset", Action([@Reset($count)]), "secondary"), Button("Delete", Action([@ToAssistant("Delete it")]), "tertiary", "destructive"), IconButton("Open docs", Icon("external-link"), Action([@OpenUrl("https://www.openui.com")]), "secondary")])
""",
    ),
    Example(
        "TagBlock and Tag",
        r"""
root = Stack([TagBlock(["python", "gradio", "streaming"]), row])
row = Stack([Tag("Healthy", Icon("circle-check"), "md", "success"), Tag("Degraded", Icon("triangle-alert"), "md", "warning"), Tag("Down", Icon("x-circle"), "md", "danger"), Tag("Beta", null, "sm", "info")], "row")
""",
    ),
    Example(
        "EntityList",
        r"""
root = Stack([CardHeader("Order 4127"), EntityList([{left: "Masala chai", right: "$4.50", rightVariant: "number"}, {left: "Samosa x2", right: "$6.00", rightVariant: "number"}], "default", {left: "Item", right: "Price"}, {left: "Total", right: "$10.50", rightVariant: "number"})])
""",
    ),
    Example(
        "ListBlock and ListItem",
        r"""
root = Stack([ListBlock([ListItem("Read the spec", "language.md, sections 1 to 9"), ListItem("Run the fixtures", "59 programs, 12 interactions", null, "Run", Action([@ToAssistant("Run the fixtures")])), ListItem("Ship", "Space, PyPI and the repo")], "number")])
""",
    ),
    Example(
        "Text, BoldText, IconText, ImageText and the metric indicators",
        r"""
root = Stack([OverviewCardBlock([one, two, three, four], "grid")])
one = OverviewCardItem("rev", IconText(Icon("dollar-sign"), "success", "md", "Revenue", "This quarter"), MetricIndicatorInline("$84,200", "vs last quarter", {direction: "up", value: 12}))
two = OverviewCardItem("orders", Text("text", "Orders", "2,317 placed"), MetricIndicatorInline("2,317", "", {direction: "down", value: 3}))
three = OverviewCardItem("aov", BoldText("text", "Average order"), MetricIndicatorInline("$36.30"))
four = OverviewCardItem("top", ImageText("https://picsum.photos/seed/tea/96/96", "Tea", "Top product", "Masala chai"), MetricIndicatorInline("612 sold"))
""",
    ),
    Example(
        "SnippetCardBlock and SnippetCardItem",
        r"""
root = Stack([SnippetCardBlock([SnippetCardItem("cpu", IconText(Icon("cpu"), "neutral", "md", "CPU"), BoldText("number", "38%")), SnippetCardItem("mem", IconText(Icon("database"), "neutral", "md", "Memory"), BoldText("number", "6.1 GB")), SnippetCardItem("up", IconText(Icon("clock"), "neutral", "md", "Uptime"), Text("text", "21 days"))], "grid")])
""",
    ),
    Example(
        "ContextCardBlock and ContextCardItem",
        r"""
root = Stack([ContextCardBlock([ContextCardItem("kyoto", "Kyoto", "Temples, gardens and tea houses.", "gray", "https://picsum.photos/seed/kyoto/480/240", "Kyoto street"), ContextCardItem("osaka", Tag("Food", null, "sm", "info"), "Street food at Dotonbori.")], "grid", true, Action([@ToAssistant("Tell me more")]))])
""",
    ),
    Example(
        "CompositeCardBlock and CompositeCardItem",
        r"""
root = Stack([CompositeCardBlock([air, pro], "grid")])
air = CompositeCardItem("air", ImageTextLarge("https://picsum.photos/seed/laptop/320/180", "Laptop", "Air 13", "1.2 kg, 18 hours"), [TagBlock(["light", "quiet"])], {price: MetricIndicatorWithStrikethrough("$999", "launch price", "$1,199", {direction: "down", value: 17}), button: Button("Choose", Action([@ToAssistant("Choose Air 13")]))})
pro = CompositeCardItem("pro", IconText(Icon("laptop"), "info", "md", "Pro 16", "M5 Max"), [TextContent("For video and large models.")], {price: BoldText("number", "$2,499"), button: Button("Choose", Action([@ToAssistant("Choose Pro 16")]))})
""",
    ),
    Example(
        "VisualCardBlock and VisualCardItem",
        r"""
root = Stack([VisualCardBlock([VisualCardItem(BoldText("text", "Northern lights"), "aurora", "https://picsum.photos/seed/aurora/480/320", Tag("Iceland", null, "sm", "neutral"), "Aurora"), VisualCardItem(BoldText("text", "Desert dunes"), "dunes", "https://picsum.photos/seed/dunes/480/320", Tag("Morocco", null, "sm", "neutral"), "Dunes")], "carousel")])
""",
    ),
    Example(
        "Modal",
        r"""
$open = false
root = Stack([TextContent("A modal opens over the page and closes with its X."), Button("Open the modal", Action([@Set($open, true)])), dialog])
dialog = Modal("Invite a teammate", $open, [Form("invite", Buttons([Button("Send invite", Action([@ToAssistant("Send the invite"), @Set($open, false)]))]), [FormControl("Email", Input("email", "name@company.com", "email", {required: true, email: true}))])], "md")
""",
    ),
    Example(
        "Chat library: Card with sources, SectionBlock and FollowUpBlock",
        r"""
root = Card([TextContent("Gradio 6 renders components from Python [1] and OpenUI Lang streams them [2]."), sections, FollowUpBlock([FollowUpItem("Show me a chart"), FollowUpItem("Make it a form")])], [{title: "Gradio docs", sourceName: "gradio.app", url: "https://www.gradio.app/docs"}, {title: "OpenUI Lang", sourceName: "openui.com", url: "https://www.openui.com"}])
sections = SectionBlock([SectionItem("why", "Why native components", [TextContent("Events, state and themes come from Gradio.")]), SectionItem("how", "How streaming works", [TextContent("Every chunk is parsed; complete statements draw at once.")])], true)
""",
        "chat",
    ),
)

__all__ = ["GALLERY", "Example"]
