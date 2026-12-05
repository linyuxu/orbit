import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

@main
struct OrbitWidgets: WidgetBundle {
    var body: some Widget { CallLiveActivity() }
}

struct CallLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: CallAttributes.self) { ctx in
            LockScreenCall(ctx: ctx)
                .activityBackgroundTint(Color.black.opacity(0.78))
                .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { ctx in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Label { Text(ctx.attributes.name).lineLimit(1) } icon: { Image(systemName: "waveform") }
                        .font(.subheadline).foregroundStyle(.green)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Text(timerInterval: ctx.attributes.started...Date.distantFuture, countsDown: false)
                        .monospacedDigit().font(.subheadline).frame(width: 56)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack(spacing: 28) {
                        Text(ctx.state.muted ? "Muted" : ctx.state.phase).font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        SpeakerButton(on: ctx.state.speaker)
                        EndButton()
                    }
                }
            } compactLeading: {
                Image(systemName: "waveform").foregroundStyle(.green)
            } compactTrailing: {
                Text(timerInterval: ctx.attributes.started...Date.distantFuture, countsDown: false)
                    .monospacedDigit().frame(width: 42).font(.caption2)
            } minimal: {
                Image(systemName: "waveform").foregroundStyle(.green)
            }
        }
    }
}

struct LockScreenCall: View {
    let ctx: ActivityViewContext<CallAttributes>
    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: "waveform").font(.title2).foregroundStyle(.green)
            VStack(alignment: .leading, spacing: 2) {
                Text(ctx.attributes.name).font(.headline).foregroundStyle(.white).lineLimit(1)
                HStack(spacing: 6) {
                    Text(ctx.state.muted ? "Muted" : ctx.state.phase)
                    Text("·")
                    Text(timerInterval: ctx.attributes.started...Date.distantFuture, countsDown: false).monospacedDigit()
                }
                .font(.subheadline).foregroundStyle(.white.opacity(0.7))
            }
            Spacer()
            SpeakerButton(on: ctx.state.speaker)
            EndButton()
        }
        .padding(.horizontal, 16).padding(.vertical, 14)
    }
}

struct SpeakerButton: View {
    let on: Bool
    var body: some View {
        Button(intent: SpeakerIntent(on: !on)) {
            Image(systemName: on ? "speaker.wave.2.fill" : "iphone")
                .font(.title3).frame(width: 46, height: 46)
                .background(on ? Color.white : Color.white.opacity(0.18), in: Circle())
                .foregroundStyle(on ? Color.black : Color.white)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(on ? "Speaker on: the receiver" : "Receiver: the speaker")
    }
}

struct EndButton: View {
    var body: some View {
        Button(intent: EndCallIntent()) {
            Image(systemName: "phone.down.fill")
                .font(.title3).frame(width: 46, height: 46)
                .background(Color.red, in: Circle()).foregroundStyle(.white)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("End the call")
    }
}
