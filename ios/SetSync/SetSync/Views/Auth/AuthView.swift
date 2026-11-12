import SwiftUI
struct AuthView: View {
    @Environment(AppStore.self) private var store
    @State private var registering = false
    @State private var name = ""
    @State private var email = ""
    @State private var password = ""
    var body: some View {
        NavigationStack {
            Screen {
                VStack(alignment: .leading, spacing: 14) {
                    Image(systemName: "waveform.path").font(.system(size: 48, weight: .light)).foregroundStyle(SetSyncStyle.accent).padding(.top, 35)
                    Text("SetSync").font(.system(size: 44, weight: .bold, design: .rounded))
                    Text("Your favorites.\nYour friends. One festival.").font(.title2).foregroundStyle(.secondary)
                }.padding(.bottom, 15)
                Card {
                    Picker("Account", selection: $registering) { Text("Sign in").tag(false); Text("Create account").tag(true) }.pickerStyle(.segmented)
                    if registering { TextField("Your name", text: $name).textContentType(.name).padding(10).background(.quaternary, in: RoundedRectangle(cornerRadius: 8)) }
                    TextField("Email", text: $email).keyboardType(.emailAddress).textInputAutocapitalization(.never).autocorrectionDisabled().textContentType(.emailAddress).padding(10).background(.quaternary, in: RoundedRectangle(cornerRadius: 8))
                    SecureField("Password", text: $password).textContentType(registering ? .newPassword : .password).padding(10).background(.quaternary, in: RoundedRectangle(cornerRadius: 8))
                    if registering { Text("Use at least 8 characters.").font(.caption).foregroundStyle(.secondary) }
                    PrimaryButton(title: registering ? "Create account" : "Sign in", enabled: !store.busy && email.contains("@") && password.count >= (registering ? 8 : 1) && (!registering || name.nonempty != nil)) {
                        Task { await store.perform { try await store.authenticate(email: email.trimmingCharacters(in: .whitespaces), password: password, name: registering ? name.nonempty : nil) }; password = "" }
                    }
                }
                if store.hasSavedCopy { Button { do { try store.openSavedCopy() } catch { store.errorMessage = error.localizedDescription } } label: { Label("Open my saved festival", systemImage: "arrow.down.circle") }.frame(maxWidth: .infinity) }
                Text("Plan together, keep your own schedule, and find each other between sets.").font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: .infinity)
            }.navigationTitle("").navigationBarTitleDisplayMode(.inline)
        }
    }
}
