import SwiftUI
struct DescribeRequestView: View {
    @Environment(AppStore.self) private var store
    @State private var text = ""
    @State private var groupScope = false
    @State private var parsed: ParsedConstraintResponse?
    @State private var reviewing = false
    @Environment(\.dismiss) private var dismiss
    @AppStorage("requestDraft") private var draft = ""
    var body: some View {
        SheetShell(title: "Describe a request") {
            Screen {
                Eyebrow("Applies to")
                Picker("Applies to", selection: $groupScope) { Text("Only me").tag(false); if store.isOrganizer { Text("Whole group").tag(true) } }.pickerStyle(.segmented)
                Card {
                    Text("What would make your day better?").font(.title3.bold())
                    TextField("I need a 30-minute dinner break between 6 and 8 pm…", text: $text, axis: .vertical).lineLimit(5...10).padding(10).background(.quaternary, in: RoundedRectangle(cornerRadius: 10))
                    Text("SetSync turns this into planning inputs you can check and correct. Your schedule stays unchanged until you apply a plan.").font(.footnote).foregroundStyle(.secondary)
                }
                PrimaryButton(title: "Interpret request", symbol: "sparkles", enabled: store.writable && text.nonempty != nil) {
                    Task { if await store.perform({ parsed = try await store.parse(text) }) { reviewing = true } }
                }
                Text("Closing keeps a draft on this phone.").font(.caption).foregroundStyle(.secondary)
            }.navigationDestination(isPresented: $reviewing) { if let parsed { ConstraintReviewView(parsed: parsed, appliesToGroup: groupScope, original: text, onApplied: { dismiss() }) } }
                .onAppear { text = draft }.onChange(of: text) { _, value in draft = value; parsed = nil }
        }
    }
}
struct ConstraintReviewView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    let parsed: ParsedConstraintResponse
    let appliesToGroup: Bool
    let original: String
    @State private var edits: [ConstraintDraft] = []
    var onApplied: () -> Void = {}
    @State private var workflow = ReviewedRequestWorkflow()
    @State private var showOptions = false
    @State private var objective: ScheduleObjective?
    struct ConstraintDraft: Identifiable {
        var id = UUID(); var type: String; var parameters: String; var replacesId: String? = nil
    }
    private var valid: Bool { !edits.isEmpty && edits.allSatisfy { $0.type.nonempty != nil && (try? JSONSerialization.jsonObject(with: Data($0.parameters.utf8))) is [String: Any] } }
    var body: some View {
        Screen {
            StatusBanner(title: "Request · \(appliesToGroup ? "whole group" : "only you")", message: original, symbol: "text.bubble")
            Card { Eyebrow("SetSync understood"); Text(parsed.explanation) }
            ForEach($edits) { $edit in
                Card {
                    Text(edit.type.replacingOccurrences(of: "_", with: " ").capitalized).font(.headline)
                    if edit.replacesId != nil {
                        Label("Replaces your earlier \(edit.type.replacingOccurrences(of: "_", with: " ")) input", systemImage: "arrow.triangle.2.circlepath")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    ConstraintParameterEditor(parameters: $edit.parameters)
                }.disabled(workflow.started)
            }
            if !valid && !workflow.started { Text("Review the fields before generating options.").font(.caption).foregroundStyle(.secondary) }
            ScheduleObjectivePicker(selection: $objective)
            PrimaryButton(title: workflow.started && !workflow.generated ? "Retry generating options" : "Generate options", symbol: "sparkles", enabled: store.writable && (workflow.started || valid)) {
                Task {
                    let inputs = edits.map { ConstraintCreateRequest(userId: appliesToGroup ? nil : store.user?.id, type: $0.type, parametersJson: $0.parameters,
                                                                     replacesId: appliesToGroup ? nil : $0.replacesId) }
                    if await store.perform({ try await workflow.generate(store: store, inputs: inputs, objective: objective) }) { showOptions = true }
                }
            }
            if workflow.started { Button("Edit reviewed inputs") { Task { await store.perform { try await workflow.editInputs(store: store) } } }.disabled(!store.writable) }
            Text(workflow.started ? "Inputs saved. Your plan stays unchanged until you apply an option." : "Uses these reviewed inputs to create schedule options. Your plan changes only when you apply an option.").font(.caption).foregroundStyle(.secondary)
        }.navigationTitle("Review interpretation").navigationBarTitleDisplayMode(.inline)
            .onAppear { if edits.isEmpty { edits = parsed.constraints.map { ConstraintDraft(type: $0.type, parameters: $0.parametersJson, replacesId: $0.replacesId) } } }
            .navigationDestination(isPresented: $showOptions) { ScheduleOptionsContent(onApplied: onApplied) }
    }
}
struct PlanningInputsView: View {
    @Environment(AppStore.self) private var store
    @State private var describe = false
    @State private var options = false
    @State private var deleting: SchedulingConstraint?
    @State private var maximumWalk = 20
    @State private var suggestion = ""
    @State private var objective: ScheduleObjective?
    var body: some View {
        @Bindable var store = store
        Screen {
            Text("Used to generate plan options").foregroundStyle(.secondary)
            Card {
                ActionRow(title: "Preferences included", subtitle: "\(Set(store.preferences.map(\.userId)).count) of \(store.members.count) members", symbol: "person.3")
                Divider()
                Stepper("Estimated walk between stages: \(store.walkingMinutes) min", value: $store.walkingMinutes, in: 5...60, step: 5)
                Text("Used to generate group options and flag timing issues in your personal plan. Check the official festival map for actual walking times.").font(.caption).foregroundStyle(.secondary)
                Stepper("Maximum acceptable walk: \(maximumWalk) min", value: $maximumWalk, in: 5...60, step: 5)
                Button("Save maximum walking preference") { Task { await store.perform { try await store.saveConstraints([ConstraintCreateRequest(userId: store.user?.id, type: "max_walking_time", parametersJson: "{\"max_minutes\":\(maximumWalk)}")]) } } }.disabled(!store.writable)
            }
            Eyebrow("Saved inputs")
            if store.constraints.isEmpty { Card { Text("No extra inputs yet. Describe a break, walking time, or a planning constraint.").foregroundStyle(.secondary) } }
            ForEach(store.constraints) { input in
                Card {
                    HStack { Text(input.type.replacingOccurrences(of: "_", with: " ").capitalized).font(.headline); Spacer(); Button { deleting = input } label: { Image(systemName: "trash") }.accessibilityLabel("Delete \(input.type) input").disabled(!store.writable) }
                    Text(input.userId.map { "Only \(store.person($0))" } ?? "Whole group").font(.caption).foregroundStyle(.secondary)
                    ConstraintSummary(parameters: input.parametersJson)
                }
            }
            ScheduleObjectivePicker(selection: $objective)
            PrimaryButton(title: "Generate options", symbol: "sparkles", enabled: store.writable && store.group != nil) {
                Task { if await store.perform({ try await store.generate(objective: objective) }) { options = true } }
            }
            Card {
                Eyebrow("AI recommendations")
                TextField("What should the recommendations favor?", text: $suggestion, axis: .vertical).lineLimit(2...4)
                Button("Suggest schedules") { Task { if await store.perform({ try await store.generate(aiText: suggestion) }) { options = true } } }.disabled(!store.writable || suggestion.nonempty == nil)
            }
            Button { describe = true } label: { Label("Describe another request", systemImage: "text.bubble") }.disabled(!store.writable)
        }.navigationTitle("Planning inputs").navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $describe) { DescribeRequestView() }
            .sheet(isPresented: $options) { ScheduleOptionsView { options = false } }
            .confirmationDialog("Delete this planning input?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                Button("Delete input", role: .destructive) { if let deleting { Task { await store.perform { try await store.deleteConstraint(deleting) }; self.deleting = nil } } }
            } message: { Text("Your current plan stays unchanged.") }
    }
}

struct ScheduleObjectivePicker: View {
    @Binding var selection: ScheduleObjective?

    var body: some View {
        Picker("Optimization objective", selection: $selection) {
            Text("Compare strategies").tag(nil as ScheduleObjective?)
            ForEach(ScheduleObjective.allCases, id: \.self) { objective in
                Text(objective.title).tag(Optional(objective))
            }
        }
    }
}
