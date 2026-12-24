// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "chrome/browser/env/env_overlay.h"

#include <algorithm>
#include <cmath>
#include <iterator>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "base/environment.h"
#include "base/files/file_path.h"
#include "base/files/file_util.h"
#include "base/json/json_reader.h"
#include "base/logging.h"
#include "base/memory/raw_ptr.h"
#include "base/memory/weak_ptr.h"
#include "base/functional/bind.h"
#include "base/functional/callback_helpers.h"
#include "base/task/single_thread_task_runner.h"
#include "base/time/time.h"
#include "base/unguessable_token.h"
#include "base/values.h"
#include "base/timer/timer.h"
#include "base/strings/utf_string_conversions.h"
#include "base/no_destructor.h"
#include "base/supports_user_data.h"
#include "base/path_service.h"
#include "base/strings/string_number_conversions.h"
#include "chrome/browser/profiles/profile.h"
#include "chrome/browser/themes/theme_service.h"
#include "chrome/browser/themes/theme_service_factory.h"
#include "chrome/browser/ui/browser_tabstrip.h"
#include "chrome/browser/ui/browser_window/public/browser_window_interface.h"
#include "chrome/browser/ui/tabs/tab_strip_model.h"
#include "components/viz/host/client_frame_sink_video_capturer.h"
#include "components/tabs/public/tab_interface.h"
#include "chrome/browser/ui/views/frame/browser_view.h"
#include "chrome/common/pref_names.h"
#include "components/prefs/pref_change_registrar.h"
#include "components/prefs/pref_service.h"
#include "content/public/browser/navigation_controller.h"
#include "content/public/browser/message_port_provider.h"
#include "content/public/browser/navigation_handle.h"
#include "content/public/browser/render_frame_host.h"
#include "content/public/browser/render_widget_host.h"
#include "content/public/browser/render_widget_host_view.h"
#include "content/public/browser/web_contents.h"
#include "content/public/browser/web_contents_observer.h"
#include "url/origin.h"
#include "media/capture/mojom/video_capture_buffer.mojom.h"
#include "mojo/public/cpp/bindings/remote.h"
#include "net/http/http_response_headers.h"
#include "third_party/skia/include/core/SkBitmap.h"
#include "third_party/skia/include/core/SkColorSpace.h"
#include "third_party/skia/include/core/SkPath.h"
#include "third_party/skia/include/core/SkPixmap.h"
#include "third_party/skia/include/core/SkPathBuilder.h"
#include "ui/aura/window.h"
#include "ui/base/metadata/metadata_header_macros.h"
#include "ui/base/metadata/metadata_impl_macros.h"
#include "ui/base/page_transition_types.h"
#include "ui/base/base_window.h"
#include "ui/compositor/layer.h"
#include "cc/paint/paint_flags.h"
#include "ui/events/event.h"
#include "ui/events/event_handler.h"
#include "ui/display/display.h"
#include "ui/display/screen.h"
#include "ui/gfx/canvas.h"
#include "ui/gfx/scoped_canvas.h"
#include "ui/gfx/font_list.h"
#include "ui/gfx/image/image_skia.h"
#include "ui/gfx/geometry/rect.h"
#include "ui/gfx/geometry/point_f.h"
#include "ui/gfx/geometry/rounded_corners_f.h"
#include "ui/gfx/geometry/skia_conversions.h"
#include "ui/views/controls/native/native_view_host.h"
#include "ui/views/controls/button/md_text_button.h"
#include "ui/views/layout/box_layout.h"
#include "chrome/browser/env/env_manager.h"
#include "ui/views/controls/webview/webview.h"
#include "ui/views/view.h"
#include "ui/views/view_observer.h"
#include "ui/views/view_targeter.h"
#include "ui/views/view_targeter_delegate.h"
#include "ui/views/widget/widget.h"
#include "url/gurl.h"
#include "url/url_constants.h"

namespace env {

// The dock meets the left, top and bottom content edges. Only the conversation
// extends above the page; its outer right corners retain their rounding.
constexpr int kMargin = 0;
constexpr int kColumnGap = 12;
// The embedded DSH sidebar folds into an icon rail below this width (measured: collapsed at 960, expanded at
// 1024), and the sidebar seats live in the expanded layout, so the layer never gets narrower than this.
constexpr int kMinLayerWidth = 1024;
// Keep the rendering viewport wide while the native clip follows the sidebar.
constexpr SkScalar kCornerRadius = 16;

class EnvOverlayHost;
class EnvOverlayClickAway;

class AgentPreviewView : public views::View,
                         private viz::mojom::FrameSinkVideoConsumer {
  METADATA_HEADER(AgentPreviewView, views::View)

 public:
  AgentPreviewView(BrowserView* browser, EnvManager* manager)
      : browser_(browser), manager_(manager) {
    SetPaintToLayer(ui::LAYER_TEXTURED);
    layer()->SetFillsBoundsOpaquely(false);
    SetVisible(false);
    SetTooltipText(u"Agent preview: drag header, resize at corner, click image to open");
    timer_.Start(FROM_HERE, base::Milliseconds(120), this,
                 &AgentPreviewView::Refresh);
  }

  ~AgentPreviewView() override { StopCapture(); }

  void SetPageBounds(const gfx::Rect& bounds) {
    if (page_bounds_ != bounds) {
      page_bounds_ = bounds;
      Place();
    }
  }
  base::WeakPtr<AgentPreviewView> GetWeakPtr() {
    return weak_factory_.GetWeakPtr();
  }

  std::string Describe() const {
    return " preview=" + bounds().ToString() +
           " preview_visible=" + (GetVisible() ? "1" : "0") +
           " preview_frame=" + (frame_.isNull() ? "0" : "1") +
           " preview_frames=" + base::NumberToString(frames_captured_);
  }

  bool ContainsRootPoint(const gfx::Point& root_point) const {
    if (!GetVisible() || !GetWidget()) {
      return false;
    }
    gfx::Point point(root_point);
    views::View::ConvertPointToTarget(GetWidget()->GetRootView(), this, &point);
    return HitTestPoint(point);
  }

  bool OnMousePressed(const ui::MouseEvent& event) override {
    if (!event.IsOnlyLeftMouseButton()) {
      return false;
    }
    press_ = event.root_location();
    initial_bounds_ = bounds();
    moved_ = false;
    resize_ = event.x() >= width() - 16 && event.y() >= height() - 16;
    move_ = !resize_ && event.y() < kHeader && event.x() < width() - 28;
    return true;
  }

  bool OnMouseDragged(const ui::MouseEvent& event) override {
    const auto delta = event.root_location() - press_;
    moved_ |= std::abs(delta.x()) + std::abs(delta.y()) > 3;
    if (moved_ && resize_) {
      preferred_width_ = std::clamp(initial_bounds_.width() + delta.x(), 160, 520);
      Place();
    } else if (moved_ && move_) {
      pinned_position_ = initial_bounds_.origin() + delta;
      Place();
    }
    return true;
  }

  void OnMouseReleased(const ui::MouseEvent& event) override {
    if (moved_ || resize_ || !GetLocalBounds().Contains(event.location())) {
      return;
    }
    if (event.y() < kHeader) {
      if (event.x() >= width() - 28 && manager_) {
        const auto& ids = manager_->agent_preview_targets();
        if (ids.size() > 1) {
          const auto it = std::ranges::find(ids, target_);
          manual_target_ = it != ids.end() && std::next(it) != ids.end()
                               ? *std::next(it) : ids.front();
          Refresh();
        }
      }
      return;
    }
    if (manager_ && !target_.empty()) {
      manager_->VisitAgentPreviewTab(target_, [](TabStripModel* strip, int index) {
        auto* tab = strip->GetTabAtIndex(index);
        auto* window = tab ? tab->GetBrowserWindowInterface() : nullptr;
        strip->ActivateTabAt(index);
        if (window && window->GetWindow()) {
          window->GetWindow()->Activate();
        }
      });
      Refresh();
    }
  }

  void OnPaint(gfx::Canvas* canvas) override {
    canvas->FillRect(GetLocalBounds(), SkColorSetRGB(24, 27, 32));
    if (!frame_.isNull()) {
      const int available_width = width() - 2;
      const int available_height = height() - kHeader - 1;
      const double scale = std::min(
          static_cast<double>(available_width) / frame_.width(),
          static_cast<double>(available_height) / frame_.height());
      const int w = std::max(1, static_cast<int>(frame_.width() * scale));
      const int h = std::max(1, static_cast<int>(frame_.height() * scale));
      canvas->DrawImageInt(frame_, 0, 0, frame_.width(), frame_.height(),
                           (width() - w) / 2,
                           kHeader + (available_height - h) / 2, w, h, true);
    }
    canvas->DrawStringRect(u"Agent", gfx::FontList(), SK_ColorWHITE,
                           gfx::Rect(8, 0, width() - 40, kHeader));
    if (manager_ && manager_->agent_preview_targets().size() > 1) {
      canvas->DrawStringRect(u">", gfx::FontList(), SK_ColorWHITE,
                             gfx::Rect(width() - 22, 0, 18, kHeader));
    }
  }

 private:
  static constexpr int kHeader = 26;
  void Place() {
    const int max_width = std::min(page_bounds_.width() - 16,
                                  (page_bounds_.height() - kHeader - 16) * 16 / 9);
    if (max_width < 100) {
      SetVisible(false);
      return;
    }
    const int w = std::min(preferred_width_, max_width);
    const int h = kHeader + w * 9 / 16;
    const auto pos = pinned_position_.value_or(
        gfx::Point(page_bounds_.right() - w - 12, page_bounds_.bottom() - h - 12));
    SetBounds(std::clamp(pos.x(), page_bounds_.x(), page_bounds_.right() - w),
              std::clamp(pos.y(), page_bounds_.y(), page_bounds_.bottom() - h),
              w, h);
  }

  void SetTarget(const std::string& target) {
    if (target_ != target) {
      target_ = target;
      StopCapture();
      SchedulePaint();
    }
  }

  void Refresh() {
    if (!manager_) {
      return;
    }
    const auto& ids = manager_->agent_preview_targets();
    if (std::ranges::find(ids, manual_target_) == ids.end()) {
      manual_target_.clear();
    }
    const std::string id = !manual_target_.empty()
                               ? manual_target_
                               : ids.empty() ? std::string() : ids.back();
    SetTarget(id);
    bool shown = false;
    if (!id.empty() && browser_->GetWidget() && browser_->GetWidget()->IsActive() &&
        width() >= 100 && page_bounds_.Contains(bounds())) {
      manager_->VisitAgentPreviewTab(id, [&](TabStripModel* strip, int index) {
        auto* contents = strip->GetWebContentsAt(index);
        if (contents == browser_->GetActiveWebContents()) {
          return;
        }
        auto* view = contents->GetRenderWidgetHostView();
        if (!view) {
          return;
        }
        shown = true;
        UpdateCapture(contents, view);
      });
    }
    SetVisible(shown);
    if (!shown) {
      StopCapture();
    }
  }

  void UpdateCapture(content::WebContents* contents,
                     content::RenderWidgetHostView* view) {
    const auto& sink = view->GetRenderWidgetHost()->GetFrameSinkId();
    const gfx::Size max_size(width() - 2, height() - kHeader - 1);
    if (!capturer_ || stopped_ || frame_sink_ != sink) {
      StopCapture();
      frame_sink_ = sink;
      // Keep the hidden renderer painting without changing its visibility or
      // forcing the widget to take focus.
      capture_ = contents->IncrementCapturerCount(gfx::Size(), true, false, false);
      capturer_ = view->CreateVideoCapturer();
      capturer_->SetIsSecure(true);
      capturer_->SetFormat(media::PIXEL_FORMAT_ARGB);
      capturer_->SetMinCapturePeriod(base::Milliseconds(66));
      capturer_->SetMinSizeChangePeriod(base::Milliseconds(120));
      capturer_->SetResolutionConstraints(gfx::Size(1, 1), max_size, false);
      capture_size_ = max_size;
      capturer_->Start(this, viz::mojom::BufferFormatPreference::kDefault);
    } else if (capture_size_ != max_size) {
      capturer_->SetResolutionConstraints(gfx::Size(1, 1), max_size, false);
      capture_size_ = max_size;
    }
  }

  void StopCapture() {
    if (capturer_) {
      capturer_->StopAndResetConsumer();
      capturer_.reset();
    }
    capture_.RunAndReset();
    frame_ = gfx::ImageSkia();
    stopped_ = false;
  }

  void OnFrameCaptured(
      media::mojom::VideoBufferHandlePtr data,
      media::mojom::VideoFrameInfoPtr info,
      const gfx::Rect& content_rect,
      mojo::PendingRemote<viz::mojom::FrameSinkVideoConsumerFrameCallbacks>
          callbacks) override {
    mojo::Remote<viz::mojom::FrameSinkVideoConsumerFrameCallbacks> release(
        std::move(callbacks));
    if (!data->is_read_only_shmem_region() ||
        info->pixel_format != media::PIXEL_FORMAT_ARGB ||
        content_rect.IsEmpty() ||
        !gfx::Rect(info->coded_size).Contains(content_rect)) {
      return;
    }
    auto mapping = data->get_read_only_shmem_region().Map();
    const SkImageInfo layout = SkImageInfo::MakeN32(
        info->coded_size.width(), info->coded_size.height(), kPremul_SkAlphaType,
        info->color_space.ToSkColorSpace());
    const size_t row_bytes = media::VideoFrame::RowBytes(
        media::VideoFrame::Plane::kARGB, info->pixel_format,
        info->coded_size.width());
    if (!mapping.IsValid() || mapping.size() < layout.computeByteSize(row_bytes)) {
      return;
    }
    const SkPixmap pixels(layout, mapping.data(), row_bytes);
    SkPixmap cropped;
    SkBitmap bitmap;
    if (!pixels.extractSubset(&cropped, gfx::RectToSkIRect(content_rect)) ||
        !bitmap.tryAllocPixels(cropped.info()) ||
        !cropped.readPixels(bitmap.pixmap())) {
      return;
    }
    if (release.is_bound()) {
      release->Done();
    }
    bitmap.setImmutable();
    frame_ = gfx::ImageSkia::CreateFrom1xBitmap(bitmap);
    ++frames_captured_;
    SchedulePaint();
  }

  void OnNewCaptureVersion(const media::CaptureVersion&) override {}
  void OnFrameWithEmptyRegionCapture() override {}
  void OnStopped() override { stopped_ = true; }
  void OnLog(const std::string&) override {}

  raw_ptr<BrowserView> browser_;
  raw_ptr<EnvManager> manager_;
  base::RepeatingTimer timer_;
  size_t frames_captured_ = 0;
  viz::FrameSinkId frame_sink_;
  gfx::Size capture_size_;
  gfx::Rect page_bounds_;
  gfx::Rect initial_bounds_;
  gfx::Point press_;
  std::optional<gfx::Point> pinned_position_;
  int preferred_width_ = 256;
  bool moved_ = false;
  bool move_ = false;
  bool resize_ = false;
  bool stopped_ = false;
  std::string target_;
  std::string manual_target_;
  gfx::ImageSkia frame_;
  base::ScopedClosureRunner capture_;
  std::unique_ptr<viz::ClientFrameSinkVideoCapturer> capturer_;
  base::WeakPtrFactory<AgentPreviewView> weak_factory_{this};
};

BEGIN_METADATA(AgentPreviewView)
END_METADATA

class EnvAutomationCursorView : public views::View {
  METADATA_HEADER(EnvAutomationCursorView, views::View)

 public:
  EnvAutomationCursorView() {
    SetCanProcessEventsWithinSubtree(false);
    SetFocusBehavior(FocusBehavior::NEVER);
    // A dedicated composited layer is required because the DSH WebContents
    // is hosted by a NativeViewHost. The layer stays transparent to input but
    // can paint above the native page surface.
    SetPaintToLayer(ui::LAYER_TEXTURED);
    layer()->SetFillsBoundsOpaquely(false);
    SetVisible(false);
  }

  EnvAutomationCursorView(const EnvAutomationCursorView&) = delete;
  EnvAutomationCursorView& operator=(const EnvAutomationCursorView&) = delete;
  ~EnvAutomationCursorView() override = default;

  base::WeakPtr<EnvAutomationCursorView> GetWeakPtr() {
    return weak_factory_.GetWeakPtr();
  }

  int ShowAt(const gfx::PointF& target, std::string action) {
    const base::TimeTicks now = base::TimeTicks::Now();
    from_ = has_position_ ? position_ : target;
    target_ = target;
    position_ = from_;
    action_ = std::move(action);
    const float dx = target_.x() - from_.x();
    const float dy = target_.y() - from_.y();
    const float distance = std::sqrt(dx * dx + dy * dy);
    if (distance > 4.0f) {
      const float inverse_distance = 1.0f / distance;
      const float normal_x = -dy * inverse_distance;
      const float normal_y = dx * inverse_distance;
      const float arc = std::clamp(distance * 0.16f, 14.0f, 92.0f);
      arc_side_ = -arc_side_;
      control_ = gfx::PointF(
          (from_.x() + target_.x()) * 0.5f + normal_x * arc * arc_side_,
          (from_.y() + target_.y()) * 0.5f + normal_y * arc * arc_side_);
    } else {
      control_ = gfx::PointF((from_.x() + target_.x()) * 0.5f,
                             (from_.y() + target_.y()) * 0.5f);
    }
    started_ = now;
    const int duration_ms = distance <= 4.0f
                                ? (action_ == "click" ? 80 : 100)
                                : std::clamp(140 + static_cast<int>(distance * 0.22f),
                                             170, 460);
    duration_ = base::Milliseconds(duration_ms);
    visible_ = true;
    SetVisible(true);
    idle_timer_.Stop();
    timer_.Start(FROM_HERE, base::Milliseconds(16),
                 base::BindRepeating(&EnvAutomationCursorView::Animate,
                                     weak_factory_.GetWeakPtr()));
    SchedulePaint();
    idle_timer_.Start(
        FROM_HERE, duration_ + base::Milliseconds(1200),
        base::BindOnce(&EnvAutomationCursorView::HideCursor,
                       weak_factory_.GetWeakPtr()));
    has_position_ = true;
    return duration_ms;
  }

  void HideCursor() {
    timer_.Stop();
    idle_timer_.Stop();
    visible_ = false;
    SetVisible(false);
    SchedulePaint();
  }

 protected:
  void OnPaint(gfx::Canvas* canvas) override {
    if (!visible_) {
      return;
    }
    const base::TimeDelta age = base::TimeTicks::Now() - started_;
    const gfx::PointF p = position_;

    const auto feedback_age = age - duration_;
    if (action_ == "click" && !feedback_age.is_negative() &&
        feedback_age < kClickFeedbackDuration) {
      const float progress = static_cast<float>(
          feedback_age / kClickFeedbackDuration);
      const float remaining = 1.0f - progress;
      const float fade = remaining * remaining;
      const float radius = 6.0f + 18.0f * (1.0f - fade);
      cc::PaintFlags feedback;
      feedback.setAntiAlias(true);
      feedback.setColor(SkColorSetARGB(
          static_cast<int>(15.0f * fade), 59, 130, 246));
      for (int band = 6; band > 0; --band) {
        canvas->DrawCircle(p, radius * (0.40f + 0.13f * band), feedback);
      }
      const float flash = std::max(0.0f, 1.0f - progress * 3.0f);
      feedback.setColor(SkColorSetARGB(
          static_cast<int>(220.0f * flash), 147, 197, 253));
      canvas->DrawCircle(p, 2.6f, feedback);
      feedback.setStyle(cc::PaintFlags::kStroke_Style);
      feedback.setStrokeWidth(0.8f + remaining);
      feedback.setColor(SkColorSetARGB(
          static_cast<int>(205.0f * fade), 37, 99, 235));
      canvas->DrawCircle(p, radius, feedback);
    }

    const auto settle_age = age - duration_ - SettleDelay();
    float angle = 0.0f;
    if (!settle_age.is_negative() && settle_age < kSettleDuration) {
      const float progress = static_cast<float>(settle_age / kSettleDuration);
      const float remaining = 1.0f - progress;
      // A small overshoot and a softer return, pivoting at the click point.
      angle = 12.0f * remaining * remaining * std::sin(7.2f * progress);
    }

    auto pointer_path = [](const gfx::PointF& origin, float dy) {
      const float x = origin.x();
      const float y = origin.y() + dy;
      SkPathBuilder path;
      path.moveTo(x, y + 3.0f);
      path.cubicTo(x, y + 0.3f, x + 1.5f, y - 0.7f, x + 3.8f, y + 0.9f);
      path.lineTo(x + 18.4f, y + 11.2f);
      path.cubicTo(x + 21.2f, y + 13.2f, x + 20.6f, y + 15.7f,
                   x + 17.2f, y + 16.1f);
      path.lineTo(x + 14.7f, y + 16.4f);
      path.quadTo(x + 12.8f, y + 16.6f, x + 13.6f, y + 18.3f);
      path.lineTo(x + 15.6f, y + 22.7f);
      path.cubicTo(x + 17.4f, y + 26.6f, x + 11.9f, y + 29.1f,
                   x + 10.0f, y + 25.3f);
      path.lineTo(x + 7.6f, y + 20.2f);
      path.quadTo(x + 6.9f, y + 18.8f, x + 5.8f, y + 20.0f);
      path.lineTo(x + 4.8f, y + 21.1f);
      path.cubicTo(x + 2.9f, y + 23.3f, x + 0.3f, y + 22.3f,
                   x + 0.3f, y + 19.2f);
      path.close();
      return path.detach();
    };

    gfx::ScopedCanvas cursor_canvas(canvas);
    if (angle != 0.0f) {
      canvas->sk_canvas()->translate(p.x(), p.y());
      canvas->sk_canvas()->rotate(angle);
      canvas->sk_canvas()->translate(-p.x(), -p.y());
    }
    const SkPath pointer = pointer_path(p, 0.0f);
    cc::PaintFlags paint;
    paint.setAntiAlias(true);
    paint.setColor(SkColorSetARGB(65, 15, 23, 42));
    canvas->DrawPath(pointer_path(p, 2.0f), paint);
    paint.setColor(SkColorSetRGB(37, 99, 235));
    canvas->DrawPath(pointer, paint);
    paint.setStyle(cc::PaintFlags::kStroke_Style);
    paint.setStrokeJoin(cc::PaintFlags::kRound_Join);
    paint.setStrokeWidth(1.6f);
    paint.setColor(SK_ColorWHITE);
    canvas->DrawPath(pointer, paint);
  }

 private:
  static constexpr auto kClickFeedbackDuration = base::Milliseconds(360);
  static constexpr auto kSettleDuration = base::Milliseconds(390);

  base::TimeDelta SettleDelay() const {
    return action_ == "click" ? kClickFeedbackDuration : base::TimeDelta();
  }

  void Animate() {
    const auto age = base::TimeTicks::Now() - started_;
    const float raw = std::clamp(
        static_cast<float>(age.InMicroseconds()) /
            static_cast<float>(duration_.InMicroseconds()),
        0.0f, 1.0f);
    // Smoothstep gives the pointer acceleration at launch and deceleration at
    // arrival. The quadratic control point adds the visible arc between
    // commands without changing the input coordinates sent to the page.
    const float eased = raw * raw * (3.0f - 2.0f * raw);
    const float inverse = 1.0f - eased;
    const gfx::PointF next_position(
        inverse * inverse * from_.x() + 2.0f * inverse * eased * control_.x() +
            eased * eased * target_.x(),
        inverse * inverse * from_.y() + 2.0f * inverse * eased * control_.y() +
            eased * eased * target_.y());
    position_ = next_position;
    if (raw >= 1.0f) {
      position_ = target_;
      if (age >= duration_ + SettleDelay() + kSettleDuration) {
        timer_.Stop();
      }
    }
    SchedulePaint();
  }

  gfx::PointF from_;
  gfx::PointF control_;
  gfx::PointF target_;
  gfx::PointF position_;
  std::string action_ = "move";
  base::TimeTicks started_;
  base::TimeDelta duration_ = base::Milliseconds(90);
  float arc_side_ = 1.0f;
  bool has_position_ = false;
  bool visible_ = false;
  base::RepeatingTimer timer_;
  base::OneShotTimer idle_timer_;
  base::WeakPtrFactory<EnvAutomationCursorView> weak_factory_{this};
};

BEGIN_METADATA(EnvAutomationCursorView)
END_METADATA

namespace {

const char kAssistantContentsKey = 0;
const char kAssistantAuxiliaryContentsKey = 0;

// Only the product's local DSH launcher uses this route. Other overlay URLs
// (including deep links) must retain their exact navigation semantics.
bool IsWorkbenchLaunch(const GURL& url) {
  return url.SchemeIs("http") && url.host() == "127.0.0.1" && url.has_port() &&
         !url.has_username() && !url.has_password() && url.path() == "/" &&
         url.query().starts_with("token=") && url.query().size() > 6 &&
         url.query().find('&') == std::string_view::npos && !url.has_ref();
}

// A separate, browser-owned surface. The plugin mounts its own React root in
// the named, same-origin blank window. There is no Browser or TabStripModel to
// merge into an environment when the user opens the first page.
class EnvironmentWindowView : public views::WebView {
  METADATA_HEADER(EnvironmentWindowView, views::WebView)

 public:
  explicit EnvironmentWindowView(content::BrowserContext* context)
      : views::WebView(context) {}

  void CloseContents(content::WebContents* source) override {
    if (GetWidget() && source == web_contents()) {
      // Closing the widget destroys its WebContents. Leave the delegate call
      // before destroying either object.
      base::SingleThreadTaskRunner::GetCurrentDefault()->PostTask(
          FROM_HERE, base::BindOnce(&views::Widget::Close,
                                    GetWidget()->GetWeakPtr()));
    }
  }

  void SetContentsBounds(content::WebContents* source,
                         const gfx::Rect& requested) override {
    if (GetWidget() && source == web_contents() && !requested.IsEmpty()) {
      gfx::Rect area =
          display::Screen::Get()->GetDisplayMatching(requested).work_area();
      gfx::Rect bounds(requested);
      bounds.set_width(std::max(560, bounds.width()));
      bounds.set_height(std::max(420, bounds.height()));
      bounds.AdjustToFit(area);
      GetWidget()->SetBounds(bounds);
    }
  }

  void DidStartNavigation(content::NavigationHandle* handle) override {
    // Only the opener's initial document belongs in this frameless window.
    if (handle->IsInPrimaryMainFrame() && !handle->IsSameDocument() &&
        handle->GetURL() != GURL(url::kAboutBlankURL)) {
      CloseContents(web_contents());
    }
  }

  void PrimaryMainFrameRenderProcessGone(base::TerminationStatus) override {
    CloseContents(web_contents());
  }
};

BEGIN_METADATA(EnvironmentWindowView)
END_METADATA

// WebView's default delegate drops window.open(). DSH preopens about:blank
// synchronously, then navigates that SAME window after auth_init completes.
// Retain the supplied contents, rather than reopening its initial blank URL.
class AssistantWebView : public views::WebView {
  METADATA_HEADER(AssistantWebView, views::WebView)

 public:
  AssistantWebView(content::BrowserContext* context,
                   BrowserWindowInterface* browser,
                   base::RepeatingClosure on_open)
      : views::WebView(context), browser_(browser), on_open_(std::move(on_open)) {}

  void CloseWorkspace() {
    workspace_.reset();
  }

  void PositionWorkspace(bool enlarged) {
    views::Widget* owner = GetWidget();
    if (!owner || !workspace_ || workspace_->IsClosed()) {
      return;
    }
    const gfx::Rect browser = owner->GetWindowBoundsInScreen();
    const gfx::Rect work =
        display::Screen::Get()->GetDisplayMatching(browser).work_area();
    // Size and center in screen DIPs, including the DSH rail and dock. A
    // partially off-screen owner should not put the close control out of reach.
    gfx::Rect bounds = browser;
    if (enlarged) {
      bounds = work;
      bounds.Inset(8);
    } else {
      bounds.ClampToCenteredSize(gfx::Size(
          std::clamp(browser.width() - 112, 880, 1440),
          std::clamp(browser.height() - 96, 560, 940)));
    }
    bounds.AdjustToFit(work);
    workspace_->SetBounds(bounds);
    workspace_->Show();
    workspace_->Activate();
    if (auto* contents = workspace_->GetContentsView()) {
      contents->RequestFocus();
    }
  }

  std::string WorkspaceGeometry() const {
    if (!workspace_ || workspace_->IsClosed() || !GetWidget()) {
      return " workspace=closed";
    }
    return " workspace=" + workspace_->GetWindowBoundsInScreen().ToString() +
           " owner=" + GetWidget()->GetWindowBoundsInScreen().ToString();
  }

  content::WebContents* AddNewContents(
      content::WebContents* source,
      std::unique_ptr<content::WebContents> new_contents,
      const GURL& target_url,
      WindowOpenDisposition disposition,
      const blink::mojom::WindowFeatures& window_features,
      bool user_gesture,
      bool* was_blocked) override {
    if (!browser_ || !new_contents ||
        (!target_url.is_empty() && target_url != GURL("about:blank") &&
         !target_url.SchemeIsHTTPOrHTTPS())) {
      if (was_blocked) {
        *was_blocked = true;
      }
      return nullptr;
    }
    // Match only the plugin window. In particular, a blank sign-in popup uses
    // the existing separate authorization path and keeps its own WindowProxy.
    if (source && source == web_contents() &&
        source->GetLastCommittedURL().SchemeIs("http") &&
        source->GetLastCommittedURL().host() == "127.0.0.1" &&
        (target_url.is_empty() || target_url == GURL(url::kAboutBlankURL)) &&
        new_contents->GetOpener() == source->GetPrimaryMainFrame() &&
        new_contents->GetPrimaryMainFrame()->GetFrameName() ==
            "BlueBeanEnvironmentWorkspace") {
      views::Widget* owner = GetWidget();
      if (!owner || owner->IsClosed()) {
        if (was_blocked) {
          *was_blocked = true;
        }
        return nullptr;
      }
      CloseWorkspace();
      views::Widget::InitParams params(
          views::Widget::InitParams::CLIENT_OWNS_WIDGET,
          views::Widget::InitParams::TYPE_WINDOW_FRAMELESS);
      params.name = "BlueBeanEnvironmentWorkspace";
      params.SetParent(owner);
      params.activatable = views::Widget::InitParams::Activatable::kYes;
      params.rounded_corners = gfx::RoundedCornersF(16);
      params.shadow_type = views::Widget::InitParams::ShadowType::kDrop;
      workspace_ = std::make_unique<views::Widget>(std::move(params));
      workspace_->MakeCloseSynchronous(base::BindOnce(
          &AssistantWebView::OnWorkspaceClosed, weak_factory_.GetWeakPtr()));
      new_contents->SetUserData(&kAssistantAuxiliaryContentsKey,
                                std::make_unique<base::SupportsUserData::Data>());
      auto* opened = new_contents.get();
      auto view = std::make_unique<EnvironmentWindowView>(
          source->GetBrowserContext());
      view->SetOwnedWebContents(std::move(new_contents));
      workspace_->SetContentsView(std::move(view));
      PositionWorkspace(false);
      if (was_blocked) {
        *was_blocked = false;
      }
      return opened;
    }
    // Conversation links suppress the opener. Start their navigation directly
    // in the hosting window and use the selected environment from the start.
    if (user_gesture && target_url.is_valid() &&
        target_url.SchemeIsHTTPOrHTTPS() && !new_contents->HasOpener()) {
      auto* manager = EnvManager::GetForProfile(browser_->GetProfile());
      const std::string env_id =
          manager ? manager->active_env_id() : std::string();
      bool opened = false;
      if (!env_id.empty()) {
        std::string error;
        opened = manager->NewTab(env_id, target_url.spec(), &error,
                                 /*background=*/false, /*target_id=*/nullptr,
                                 browser_);
      } else if (browser_->GetTabStripModel()) {
        opened = chrome::AddSelectedTabWithURL(
                     browser_, target_url, ui::PAGE_TRANSITION_LINK) != nullptr;
      }
      if (was_blocked) {
        *was_blocked = !opened;
      }
      if (opened) {
        on_open_.Run();
      }
      // The new tab has already started its own navigation.
      return nullptr;
    }
    new_contents->SetUserData(&kAssistantAuxiliaryContentsKey,
                             std::make_unique<base::SupportsUserData::Data>());
    // Keep account authorization separate from the selected fingerprint
    // environment; its proxy, startup gate and tab adoption do not own login.
    content::WebContents* opened = chrome::AddWebContents(
        browser_, source, std::move(new_contents), target_url,
        WindowOpenDisposition::kNewPopup, window_features,
        NavigateParams::WindowAction::kShowWindow, user_gesture);
    if (was_blocked) {
      *was_blocked = !opened;
    }
    if (opened) {
      on_open_.Run();
    }
    return opened;
  }

 private:
  void OnWorkspaceClosed(views::Widget::ClosedReason) { CloseWorkspace(); }

  raw_ptr<BrowserWindowInterface> browser_;
  base::RepeatingClosure on_open_;
  std::unique_ptr<views::Widget> workspace_;
  base::WeakPtrFactory<AssistantWebView> weak_factory_{this};
};

BEGIN_METADATA(AssistantWebView)
END_METADATA

using HostMap = std::map<BrowserView*, EnvOverlayHost*>;

HostMap& Hosts() {
  static base::NoDestructor<HostMap> hosts;
  return *hosts;
}

}  // namespace

bool IsAssistantWebContents(content::WebContents* contents) {
  return contents && contents->GetUserData(&kAssistantContentsKey);
}

bool IsAssistantAuxiliaryWebContents(content::WebContents* contents) {
  return contents && contents->GetUserData(&kAssistantAuxiliaryContentsKey);
}

// A layer above the page, parented to the BrowserView rather than to the contents container.
//
// Measured reason: as a child of `BrowserView::contents_container()` (a MultiContentsView) the host was laid
// out to 0x0 and later hidden by that view's layout while its WebContents kept painting - the layer looked
// visible but `GetVisible()` said otherwise, so the toolbar toggle always took the "show" branch. A BrowserView
// child is not managed by that layout, so the layer owns its bounds and visibility here.
class EnvOverlayHost : public views::View,
                       public views::ViewObserver,
                       public views::ViewTargeterDelegate,
                       public content::WebContentsObserver {
  METADATA_HEADER(EnvOverlayHost, views::View)

 public:
  EnvOverlayHost(content::BrowserContext* context,
                 const GURL& url,
                 BrowserView* browser_view,
                 views::View* content_area);
  EnvOverlayHost(const EnvOverlayHost&) = delete;
  EnvOverlayHost& operator=(const EnvOverlayHost&) = delete;
  ~EnvOverlayHost() override;

  // views::View:
  void Layout(PassKey) override { LayoutContents(); }

  // The layer paints its own card: the title bar sits on the same rounded rect as the WebView, so the page underneath
  // cannot bleed through the bar area (measured: the page's IP text showed through and read as junk next to 收起).
  void OnPaint(gfx::Canvas* canvas) override;

  // views::ViewObserver:
  void OnViewBoundsChanged(views::View* observed_view) override;
  void OnViewHierarchyWillBeDeleted(views::View* observed_view) override;

  void DidStartNavigation(content::NavigationHandle* handle) override;
  void DidFinishNavigation(content::NavigationHandle* navigation_handle) override;
  void DidFirstVisuallyNonEmptyPaint() override;
  void PrimaryMainFrameRenderProcessGone(base::TerminationStatus status) override;

  void InstallClickAway(aura::Window* event_window);
  void SetPageWindow(aura::Window* page_window) { page_window_ = page_window; }

  // Re-resolve the browsing page's native window; safe to call whenever it may have changed.
  void RefreshPageWindow() {
    if (!browser_view_) {
      return;
    }
    if (views::WebView* contents = browser_view_->GetActiveContentsWebView()) {
      if (contents->holder()) {
        page_window_ = contents->holder()->native_view();
      }
    }
  }

  bool IsShrunk() const { return shrunk_; }


  // A restarted workbench has a new port and token, so an existing layer has to follow the new URL instead of
  // keeping a dead page (measured: after a workbench restart the layer showed a blank page).
  void NavigateTo(const GURL& url) {
    if (!url.is_valid() || (url_ == url && !load_failed_) || !web_contents()) {
      return;
    }
    url_ = url;
    StartWorkbench();
  }
  bool IsLayerShown() const { return web_view_ && web_view_->GetVisible() && !shrunk_; }

  int SetAutomationCursor(const std::string& env_id, float x, float y,
                          const std::string& action) {
    if (!cursor_view_ || !manager_) {
      return 0;
    }
    active_env_id_ = manager_->active_env_id();
    if (env_id != active_env_id_) {
      cursor_states_[env_id] = gfx::PointF(x, y);
      return 0;
    }
    cursor_states_[env_id] = gfx::PointF(x, y);
    // NativeViewHost may add a compositor child after the overlay view. Keep
    // the marker above both the page surface and the DSH WebContents while
    // leaving hit testing disabled.
    if (browser_view_) {
      browser_view_->ReorderChildView(cursor_view_.get(),
                                      browser_view_->children().size());
    }
    return cursor_view_->ShowAt(PagePointToViewPoint(gfx::PointF(x, y)), action);
  }

  void HideAutomationCursor() {
    if (cursor_view_) {
      cursor_view_->HideCursor();
    }
  }

  void SetOverlayVisible(bool visible);
  gfx::Rect ReserveContentBounds(const gfx::Rect& bounds);
  // Width override: 0 keeps the product 2/3 rule. The DSH web client folds its sidebar into an icon rail below
  // its own breakpoint, so the sidebar seats are only reachable above that width.
  void SetWidthOverride(int width) {
    width_override_ = width;
    LayoutContents();
  }

  void SetDocked(bool docked, int conversation_width, bool fixed_right,
                 bool docked_left = false) {
    docked_right_ = docked;
    fixed_right_ = docked && fixed_right;
    docked_left_ = docked && docked_left;
    resizing_conversation_ = false;
    // Docking is an expanded presentation. If the user had previously folded
    // the conversation into the rail, restore the full workbench before
    // placing its two visible columns at the edges.
    if (docked) {
      collapsed_ = false;
    }
    if (conversation_width >= 240 && conversation_width <= 720) {
      conversation_width_ = conversation_width;
    }
    SetPageBackground(docked);
    WriteLayerStateFile();
    LayoutContents();
    if (browser_view_) {
      browser_view_->InvalidateLayout();
      if (views::Widget* widget = browser_view_->GetWidget()) {
        widget->LayoutRootViewIfNecessary();
      }
    }
    SchedulePaint();
  }

  void SetConversationWidth(int conversation_width) {
    if (conversation_width < 240 || conversation_width > 720 ||
        conversation_width_ == conversation_width) {
      return;
    }
    conversation_width_ = conversation_width;
    // The overlay WebContents keeps its full bounds during a drag. Only
    // fixed insertion needs to resize the underlying page.
    if (fixed_right_ && browser_view_) {
      browser_view_->InvalidateLayout();
    }
    SchedulePaint();
  }

  bool docked_right() const { return docked_right_; }
  bool fixed_right() const { return fixed_right_; }
  bool ShouldHandleClickAway() const {
    return IsLayerShown() && !fixed_right_ && FullViewportVisible();
  }

  void SetShrunk(bool shrunk);
  // Clicking the page no longer hides the layer: it folds back to the session rail, and whatever is running keeps
  // running (measured requirement: "clicking blank space makes it disappear but the task continues").
  // No browser-to-renderer JavaScript is needed to update the native clip.
  void WriteLayerStateFile();
  void CollapseToRail();
  void ExpandFromRail();

  bool PressLandedOnLayer(const ui::MouseEvent& event) const;
  bool PressLandedOnPage(const ui::MouseEvent& event) const;

  std::string Describe() const;

 private:
  void LayoutContents();
  void StartWorkbench();
  void BeginLoading();
  void LoadLaunchUrl();
  void ReportSlowLoad();
  void ShowLoadFailure();
  void RevealPage();
  void RetryOrReveal();
  gfx::PointF PagePointToViewPoint(const gfx::PointF& point) const {
    if (!cursor_view_ || !browser_view_) {
      return point;
    }
    // CDP coordinates are relative to the active WebContents viewport. Map
    // that viewport's live screen origin into the cursor view on every event.
    // This follows window moves, resizes, dock reservations and display DPI
    // changes instead of relying on a cached browser-frame offset.
    if (views::WebView* contents = browser_view_->GetActiveContentsWebView()) {
      // Tab selection can trigger layout between detach and attach. A creating
      // getter would install a temporary WebContents without a TabInterface.
      if (auto* web_contents = contents->web_contents();
          web_contents && !web_contents->IsBeingDestroyed()) {
        gfx::Point origin = web_contents->GetViewBounds().origin();
        views::View::ConvertPointFromScreen(cursor_view_.get(), &origin);
        return gfx::PointF(origin.x() + point.x(), origin.y() + point.y());
      }
    }
    const gfx::Rect bounds = cursor_view_->bounds();
    return gfx::PointF(point.x() - bounds.x(), point.y() - bounds.y());
  }
  gfx::Rect ContentAreaInParent() const;
  gfx::Rect VisibleCardBounds() const;
  gfx::Rect DockedSidebarBounds() const;
  gfx::Rect DockedConversationBounds() const;
  gfx::Rect DockedFilePreviewBounds() const;
  gfx::Rect MapDockRegion(const gfx::Rect& region) const;
  struct DockRegions {
    gfx::Size viewport;
    gfx::Rect conversation;
    gfx::Rect preview;
    bool operator==(const DockRegions&) const = default;
  };
  void ApplyDockRegions(DockRegions regions);
  int EffectiveConversationWidth(int viewport_width) const;
  bool IsInteractivePoint(const gfx::Point& point) const;
  bool IntersectsInteractiveRegion(const gfx::Rect& rect) const;
  void OnThemeChanged() override;
  SkColor PanelBackground() const;
  void SetPageBackground(bool transparent);
  void FollowWorkbenchTheme(ThemeService::BrowserColorScheme scheme);
  void QueueThemeSync();
  void ApplyWorkbenchTheme();
  void StopThemeSync();
  void ApplyPageAction(std::string action, int sidebar_width,
                       int conversation_width, bool fixed_right,
                       bool docked_left,
                       bool shell_ready,
                       std::optional<bool> modal_visible);
  bool FullViewportVisible() const {
    return !loading_ && (bootstrap_visible_ || modal_visible_ || !collapsed_);
  }

  bool DoesIntersectRect(const views::View* target,
                         const gfx::Rect& rect) const override {
    return IntersectsInteractiveRegion(rect);
  }

  void OnDidAddMessageToConsole(
      content::RenderFrameHost* source_frame,
      blink::mojom::ConsoleMessageLevel log_level,
      const std::u16string& message,
      int32_t line_no,
      const std::u16string& source_id,
      const std::optional<std::u16string>& untrusted_stack_trace) override;

 public:
  bool AllowsNativeEvent(gfx::NativeView child,
                         const gfx::Point& root_point) const;

 private:

  raw_ptr<BrowserView> browser_view_ = nullptr;
  raw_ptr<views::View> content_area_ = nullptr;
  raw_ptr<AssistantWebView> web_view_ = nullptr;
  // BrowserView owns both siblings. Raising the cursor changes their deletion
  // order, so the cursor may already be gone when this host tears down.
  base::WeakPtr<EnvAutomationCursorView> cursor_view_;
  base::WeakPtr<AgentPreviewView> preview_view_;
  // The layer owns its environment switcher: a plain view hierarchy above the WebView, so the DSH sidebar is not
  // involved and the old native panel stays retired.
  raw_ptr<EnvManager> manager_ = nullptr;
  std::string active_env_id_;
  std::map<std::string, gfx::PointF> cursor_states_;
  raw_ptr<aura::Window> event_window_ = nullptr;
  raw_ptr<aura::Window> page_window_ = nullptr;
  std::unique_ptr<EnvOverlayClickAway> click_away_;
  bool shrunk_ = false;
  bool collapsed_ = true;
  // A wide renderer is required for desktop layout. Until it has real content
  // only a native sidebar is painted and receives input.
  bool loading_ = true;
  bool load_failed_ = false;
  bool slow_load_ = false;
  bool visually_ready_ = false;
  bool checking_home_ = false;
  bool awaiting_commit_ = true;
  raw_ptr<views::MdTextButton> retry_button_ = nullptr;
  base::OneShotTimer load_timer_;
  base::OneShotTimer paint_timer_;
  // First-run login/setup must remain visible before the normal shell mounts.
  bool bootstrap_visible_ = true;
  bool modal_visible_ = false;
  int sidebar_width_ = 280;
  int reserved_width_ = 0;
  gfx::Rect full_content_bounds_;
  int width_override_ = 0;
  bool docked_right_ = false;
  bool fixed_right_ = false;
  bool docked_left_ = false;
  bool resizing_conversation_ = false;
  int conversation_width_ = 360;
  DockRegions dock_regions_;
  GURL url_;
  std::string theme_channel_;
  std::optional<ThemeService::BrowserColorScheme> workbench_scheme_;
  PrefChangeRegistrar theme_prefs_;
  bool theme_sync_queued_ = false;
  base::WeakPtrFactory<EnvOverlayHost> weak_factory_{this};
  base::WeakPtrFactory<EnvOverlayHost> document_weak_factory_{this};
};

// A mouse press outside the layer, on the page, hides it. Registered as a pre-target handler on the browser
// window so it observes the press before any view handles it: the event is never consumed and the page
// underneath still receives its click (measured: mousedown counter 0 -> 1 with the layer visible).
class EnvOverlayClickAway : public ui::EventHandler {
 public:
  explicit EnvOverlayClickAway(EnvOverlayHost* host) : host_(host) {}

  void OnMouseEvent(ui::MouseEvent* event) override {
    if (event->type() != ui::EventType::kMousePressed || !host_) {
      return;
    }
    // Ordinary page clicks must not re-collapse an already narrow sidebar,
    // force a synchronous disk write or dismiss a pending workbench.
    if (!host_->ShouldHandleClickAway()) {
      return;
    }
    if (host_->PressLandedOnLayer(*event)) {
      return;
    }
    if (!host_->PressLandedOnPage(*event)) {
      return;
    }
    // The same press continues to the browsing page after the conversation is clipped away.
    host_->CollapseToRail();
  }

 private:
  raw_ptr<EnvOverlayHost> host_ = nullptr;
};

EnvOverlayHost::EnvOverlayHost(content::BrowserContext* context,
                               const GURL& url,
                               BrowserView* browser_view,
                               views::View* content_area)
    : browser_view_(browser_view), content_area_(content_area) {
  SetCanProcessEventsWithinSubtree(true);
  SetEventTargeter(std::make_unique<views::ViewTargeter>(this));
  if (browser_view_) {
    manager_ = EnvManager::GetForProfile(browser_view_->GetProfile());
    if (manager_) {
      active_env_id_ = manager_->active_env_id();
    }
    // Add the pointer before the DSH host. BrowserView paints later children
    // above earlier children, so the DSH shell remains above the marker.
    cursor_view_ = browser_view_->AddChildView(
        std::make_unique<EnvAutomationCursorView>())->GetWeakPtr();
    if (manager_) {
      preview_view_ = browser_view_->AddChildView(
          std::make_unique<AgentPreviewView>(browser_view_, manager_))->GetWeakPtr();
    }
  }

  // No C++ title bar: it left an unpainted strip where the page showed through. The page draws its own collapse button
  // and asks the bridge to hide the layer; the layer itself is just the rounded card.
  web_view_ = AddChildView(std::make_unique<AssistantWebView>(
      context, browser_view_->browser(),
      base::BindRepeating(&EnvOverlayHost::SetOverlayVisible,
                          weak_factory_.GetWeakPtr(), false)));
  web_view_->SetAcceleratorHandling(
      views::WebContentsAcceleratorHandling::kEnabled);

  auto contents = content::WebContents::Create(content::WebContents::CreateParams(context));
  contents->SetUserData(&kAssistantContentsKey,
                       std::make_unique<base::SupportsUserData::Data>());
  // The normal overlay is opaque. Dock mode switches this to transparent so
  // the single WebContents can expose the browser page through its middle
  // column while keeping its own sidebar and conversation surfaces opaque.
  contents->SetPageBaseBackgroundColor(PanelBackground());
  web_view_->SetOwnedWebContents(std::move(contents));
  Observe(web_view_->web_contents());
  url_ = url;
  retry_button_ = AddChildView(std::make_unique<views::MdTextButton>(
      base::BindRepeating(&EnvOverlayHost::RetryOrReveal,
                          weak_factory_.GetWeakPtr()), u"重试"));
  retry_button_->SetVisible(false);

  browser_view_->AddObserver(this);
  if (content_area_) {
    content_area_->AddObserver(this);
  }
  SetBoundsRect(ContentAreaInParent());
  StartWorkbench();
  LOG(ERROR) << "ENVOVERLAY: attached";
}

EnvOverlayHost::~EnvOverlayHost() {
  if (preview_view_ && browser_view_) {
    browser_view_->RemoveChildViewT(preview_view_.get());
  }
  if (cursor_view_ && browser_view_) {
    browser_view_->RemoveChildViewT(cursor_view_.get());
  }
  Observe(nullptr);
  if (event_window_ && click_away_) {
    event_window_->RemovePreTargetHandler(click_away_.get());
  }
  if (content_area_) {
    content_area_->RemoveObserver(this);
  }
  if (browser_view_) {
    browser_view_->RemoveObserver(this);
  }
  auto it = Hosts().find(browser_view_);
  if (it != Hosts().end() && it->second == this) {
    Hosts().erase(it);
  }
}

void EnvOverlayHost::OnViewBoundsChanged(views::View* observed_view) {
  if (observed_view != browser_view_ && observed_view != content_area_) {
    return;
  }
  LayoutContents();
}

void EnvOverlayHost::OnViewHierarchyWillBeDeleted(views::View* observed_view) {
  // BrowserView destroys its content area before this later-added overlay.
  // Clear the observation while the view is alive: removing it in our
  // destructor otherwise dereferences an already deleted sibling.
  if (observed_view == content_area_) {
    content_area_->RemoveObserver(this);
    content_area_ = nullptr;
  }
  if (observed_view == browser_view_) {
    auto it = Hosts().find(browser_view_);
    if (it != Hosts().end() && it->second == this) {
      Hosts().erase(it);
    }
    browser_view_->RemoveObserver(this);
    browser_view_ = nullptr;
  }
}

void EnvOverlayHost::StartWorkbench() {
  // A running DSH normally already knows this browser. Let Chromium perform
  // ordinary first-party navigation. Only an explicit 401 from that exact
  // home page warrants one trip through the official sign-in URL.
  checking_home_ = IsWorkbenchLaunch(url_);
  if (url_.is_valid() && web_contents()) {
    // DidStartNavigation owns the transition to the loading rail.
    web_contents()->GetController().LoadURL(
        checking_home_ ? url_.GetWithEmptyPath() : url_, content::Referrer(),
        ui::PAGE_TRANSITION_AUTO_TOPLEVEL, std::string());
  } else {
    BeginLoading();
  }
}

void EnvOverlayHost::BeginLoading() {
  web_view_->CloseWorkspace();
  document_weak_factory_.InvalidateWeakPtrs();
  StopThemeSync();
  theme_channel_.clear();
  theme_sync_queued_ = false;
  paint_timer_.Stop();
  loading_ = true;
  load_failed_ = slow_load_ = visually_ready_ = false;
  awaiting_commit_ = true;
  bootstrap_visible_ = true;
  resizing_conversation_ = modal_visible_ = false;
  retry_button_->SetVisible(false);
  web_view_->SetCanProcessEventsWithinSubtree(false);
  load_timer_.Start(FROM_HERE, base::Seconds(12), this,
                    &EnvOverlayHost::ReportSlowLoad);
  if (browser_view_) {
    browser_view_->InvalidateLayout();
  }
  LayoutContents();
  SchedulePaint();
}

void EnvOverlayHost::LoadLaunchUrl() {
  if (web_contents() && browser_view_) {
    web_contents()->GetController().LoadURL(
        url_, content::Referrer(), ui::PAGE_TRANSITION_AUTO_TOPLEVEL,
        std::string());
  }
}

void EnvOverlayHost::ReportSlowLoad() {
  if (!loading_ || !browser_view_) {
    return;
  }
  slow_load_ = true;
  retry_button_->SetText(!url_.is_valid() ? u"收起助手"
                         : visually_ready_ ? u"显示页面" : u"重试");
  retry_button_->SetVisible(true);
  LayoutContents();
  SchedulePaint();
}

void EnvOverlayHost::ShowLoadFailure() {
  load_timer_.Stop();
  paint_timer_.Stop();
  checking_home_ = false;
  visually_ready_ = false;
  load_failed_ = true;
  ReportSlowLoad();
}

void EnvOverlayHost::RetryOrReveal() {
  if (visually_ready_) {
    RevealPage();
  } else if (url_.is_valid()) {
    StartWorkbench();
  } else {
    SetOverlayVisible(false);
  }
}

void EnvOverlayHost::RevealPage() {
  if (!loading_ || !browser_view_ || load_failed_ || awaiting_commit_) {
    return;
  }
  loading_ = false;
  slow_load_ = false;
  load_timer_.Stop();
  paint_timer_.Stop();
  retry_button_->SetVisible(false);
  web_view_->SetCanProcessEventsWithinSubtree(true);
  browser_view_->InvalidateLayout();
  LayoutContents();
  SchedulePaint();
}

void EnvOverlayHost::DidStartNavigation(content::NavigationHandle* handle) {
  if (handle->IsInPrimaryMainFrame() && !handle->IsSameDocument()) {
    BeginLoading();
  }
}

void EnvOverlayHost::DidFinishNavigation(content::NavigationHandle* handle) {
  if (!handle->IsInPrimaryMainFrame() || handle->IsSameDocument() ||
      !handle->HasCommitted()) {
    return;
  }
  document_weak_factory_.InvalidateWeakPtrs();
  ApplyDockRegions({});
  const auto* headers = handle->GetResponseHeaders();
  const int status = headers ? headers->response_code() : 0;
  const bool try_login = checking_home_ && status == 401 &&
                         handle->GetURL() == url_.GetWithEmptyPath() &&
                         handle->GetRedirectChain().size() == 1;
  checking_home_ = false;
  if (try_login) {
    base::SingleThreadTaskRunner::GetCurrentDefault()->PostTask(
        FROM_HERE, base::BindOnce(&EnvOverlayHost::LoadLaunchUrl,
                                  document_weak_factory_.GetWeakPtr()));
    return;
  }
  awaiting_commit_ = false;
  if (handle->IsErrorPage() || (status >= 400 && IsWorkbenchLaunch(url_))) {
    ShowLoadFailure();
    return;
  }
  SetPageBackground(docked_right_);
  LayoutContents();
}

void EnvOverlayHost::DidFirstVisuallyNonEmptyPaint() {
  if (!loading_ || awaiting_commit_ || load_failed_) {
    return;
  }
  visually_ready_ = true;
  if (slow_load_) {
    ReportSlowLoad();
  }
  // Standalone pages do not run the seat plugin. Prefer its layout signal
  // when present, otherwise expose painted content after a short grace period.
  if (!IsWorkbenchLaunch(url_)) {
    paint_timer_.Start(FROM_HERE, base::Milliseconds(400), this,
                       &EnvOverlayHost::RevealPage);
  }
}

void EnvOverlayHost::PrimaryMainFrameRenderProcessGone(
    base::TerminationStatus status) {
  if (browser_view_ && web_contents() && !web_contents()->IsBeingDestroyed()) {
    BeginLoading();
    ShowLoadFailure();
  }
}

gfx::Rect EnvOverlayHost::ContentAreaInParent() const {
  if (!browser_view_ || !content_area_) {
    return gfx::Rect();
  }
  // The browser layout gives us the area before reserving the sidebar. Do not
  // anchor to the inset page bounds or the host would shift with the page.
  if (!full_content_bounds_.IsEmpty()) {
    return full_content_bounds_;
  }
  gfx::Rect bounds = content_area_->bounds();
  if (bounds.IsEmpty()) {
    bounds = browser_view_->GetLocalBounds();
  }
  return bounds;
}

gfx::Rect EnvOverlayHost::ReserveContentBounds(const gfx::Rect& bounds) {
  const bool area_changed = full_content_bounds_ != bounds;
  full_content_bounds_ = bounds;
  // Leave the browsing page usable at the browser's smallest supported size.
  reserved_width_ = IsLayerShown()
      ? std::min(sidebar_width_ + kMargin * 2, std::max(0, bounds.width() - 200))
      : 0;
  if (area_changed) {
    LayoutContents();
  }
  const int right_reserved =
      IsLayerShown() && docked_right_ && fixed_right_ && FullViewportVisible()
          ? std::min(DockedConversationBounds().width() +
                         DockedFilePreviewBounds().width(),
                     std::max(0, bounds.width() - reserved_width_ - 200))
          : 0;
  gfx::Rect page = bounds;
  page.Inset(gfx::Insets::TLBR(0, reserved_width_, 0, right_reserved));
  if (preview_view_) {
    auto preview_bounds = page;
    if (docked_left_ && IsLayerShown() && FullViewportVisible()) {
      preview_bounds.Inset(gfx::Insets::TLBR(
          0, EffectiveConversationWidth(bounds.width()), 0, 0));
    }
    preview_view_->SetPageBounds(preview_bounds);
  }
  return page;
}

gfx::Rect EnvOverlayHost::VisibleCardBounds() const {
  if (!web_view_) {
    return gfx::Rect();
  }
  gfx::Rect card = web_view_->bounds();
  if (!FullViewportVisible()) {
    card.set_width(std::min(sidebar_width_, card.width()));
  }
  return card;
}

gfx::Rect EnvOverlayHost::DockedSidebarBounds() const {
  if (!web_view_) {
    return gfx::Rect();
  }
  const int width = std::min(sidebar_width_, web_view_->width());
  return gfx::Rect(0, 0, std::max(0, width), web_view_->height());
}

int EnvOverlayHost::EffectiveConversationWidth(int viewport_width) const {
  return std::min(conversation_width_,
                  std::max(0, viewport_width - sidebar_width_ - 200));
}

gfx::Rect EnvOverlayHost::MapDockRegion(const gfx::Rect& region) const {
  if (!web_view_ || region.IsEmpty() || dock_regions_.viewport.IsEmpty()) {
    return {};
  }
  // Renderer measurements are in CSS pixels. The View targeter uses DIP.
  const gfx::Rect bounds = web_view_->bounds();
  gfx::Rect rect = gfx::ScaleToRoundedRect(
      region, static_cast<float>(bounds.width()) / dock_regions_.viewport.width(),
      static_cast<float>(bounds.height()) / dock_regions_.viewport.height());
  rect.Offset(bounds.OffsetFromOrigin());
  rect.Intersect(bounds);
  return rect;
}

gfx::Rect EnvOverlayHost::DockedFilePreviewBounds() const {
  return MapDockRegion(dock_regions_.preview);
}

gfx::Rect EnvOverlayHost::DockedConversationBounds() const {
  if (!dock_regions_.viewport.IsEmpty()) {
    return MapDockRegion(dock_regions_.conversation);
  }
  if (!web_view_) {
    return gfx::Rect();
  }
  const int width = EffectiveConversationWidth(web_view_->width());
  const int left = docked_left_ ? std::min(sidebar_width_, web_view_->width())
                                : web_view_->width() - width;
  return gfx::Rect(left, 0, width, web_view_->height());
}

bool EnvOverlayHost::IsInteractivePoint(const gfx::Point& point) const {
  return IntersectsInteractiveRegion(gfx::Rect(point, gfx::Size(1, 1)));
}

bool EnvOverlayHost::IntersectsInteractiveRegion(const gfx::Rect& rect) const {
  if (loading_) {
    return GetLocalBounds().Intersects(rect);
  }
  // Login and permission dialogs can cover the transparent middle. The
  // conversation divider also needs input across it during a live drag.
  if ((bootstrap_visible_ || modal_visible_ || resizing_conversation_) &&
      web_view_) {
    return web_view_->bounds().Intersects(rect);
  }
  if (docked_right_ && FullViewportVisible()) {
    return DockedSidebarBounds().Intersects(rect) ||
           DockedConversationBounds().Intersects(rect) ||
           DockedFilePreviewBounds().Intersects(rect);
  }
  return VisibleCardBounds().Intersects(rect);
}

void EnvOverlayHost::OnThemeChanged() {
  views::View::OnThemeChanged();
  if (browser_view_ && web_view_ && GetWidget()) {
    SetPageBackground(docked_right_);
    SchedulePaint();
  }
}

SkColor EnvOverlayHost::PanelBackground() const {
  // The host itself may not have been attached to the widget yet.
  return browser_view_ && browser_view_->GetWidget()
             ? browser_view_->GetColorProvider()->GetColor(kColorToolbar)
             : SK_ColorWHITE;
}

void EnvOverlayHost::SetPageBackground(bool transparent) {
  content::WebContents* contents = web_view_ ? web_view_->web_contents() : nullptr;
  if (!contents || contents->IsBeingDestroyed()) {
    return;
  }
  const SkColor color = transparent ? SK_ColorTRANSPARENT : PanelBackground();
  contents->SetPageBaseBackgroundColor(color);
  if (content::RenderWidgetHostView* view =
          contents->GetRenderWidgetHostView()) {
    view->SetBackgroundColor(color);
  }
  // NativeViewHost embeds the renderer in an aura child layer. The renderer
  // background can be transparent while that layer is still advertised as
  // opaque, which makes the entire dock cover the browser page with white.
  // Mark both the child and its clipping container non-opaque in dock mode so
  // the middle really composites with the page below it.
  if (web_view_->holder()) {
    if (aura::Window* native = web_view_->holder()->native_view()) {
      native->layer()->SetFillsBoundsOpaquely(!transparent);
    }
    if (aura::Window* container =
            web_view_->holder()->GetNativeViewContainer()) {
      container->layer()->SetFillsBoundsOpaquely(!transparent);
    }
  }
}

void EnvOverlayHost::LayoutContents() {
  if (!web_view_) {
    return;
  }
  const gfx::Rect content = ContentAreaInParent();
  if (content.IsEmpty()) {
    return;
  }
  if (cursor_view_) {
    cursor_view_->SetBoundsRect(content);
  }
  if (manager_) {
    const std::string next_env = manager_->active_env_id();
    if (next_env != active_env_id_) {
      active_env_id_ = next_env;
      auto it = cursor_states_.find(active_env_id_);
      if (it != cursor_states_.end() && cursor_view_) {
        cursor_view_->ShowAt(PagePointToViewPoint(it->second), "move");
      }
    }
  }
  const int available = std::max(1, content.width() - kMargin * 2);
  const int viewport_width = docked_right_
      ? available
      : std::min(available, std::max(kMinLayerWidth, width_override_ > 0
          ? width_override_ : content.width() * 2 / 3 - kMargin * 2 - kColumnGap));
  const int height = std::max(1, content.height() - kMargin * 2);
  const int visible_width = FullViewportVisible() ? viewport_width
      : std::min(sidebar_width_, loading_ ? std::max(0, available - 200)
                                         : viewport_width);
  // Dock mode keeps the one WebContents over the full content area. Its page
  // background is transparent and only the two DSH columns are painted, so
  // the browser page remains visible and interactive in the middle.
  const int host_width = docked_right_ && FullViewportVisible()
      ? content.width()
      : visible_width;
  SetBoundsRect(gfx::Rect(content.x(), content.y(),
                         (shrunk_ ? 2 : host_width) + kMargin * 2,
                         content.height()));
  web_view_->SetBounds(kMargin, kMargin, shrunk_ ? 2 : viewport_width,
                       shrunk_ ? 2 : height);
  // An empty Aura clip disables clipping. Keep one pixel for the compositor
  // while the real WebContents stays visible, wide and unthrottled.
  web_view_->holder()->SetNativeViewClipRect(
      loading_ ? gfx::Rect(0, 0, 1, 1)
               : gfx::Rect(0, 0, shrunk_ ? 2 : host_width, shrunk_ ? 2 : height));
  if (retry_button_ && retry_button_->GetVisible()) {
    retry_button_->SetBounds(18, 100, std::min(108, std::max(0, host_width - 36)), 32);
  }
  web_view_->holder()->SetNativeViewCornerRadii(
      docked_right_ ? gfx::RoundedCornersF()
      : !FullViewportVisible() ? gfx::RoundedCornersF()
                 : gfx::RoundedCornersF(0, kCornerRadius, kCornerRadius, 0));
  web_view_->holder()->InvalidateLayout();
  // The renderer view can be recreated after a navigation or a renderer
  // restart. Reapply the compositor transparency after the native bounds are
  // laid out so a reload cannot restore an opaque white middle.
  SetPageBackground(docked_right_);
}

void EnvOverlayHost::OnPaint(gfx::Canvas* canvas) {
  // Paint only the visible card. A full-width backing card would cover the page
  // even after clipping its native child.
  if (!web_view_ || shrunk_) {
    return;
  }
  cc::PaintFlags flags;
  flags.setAntiAlias(true);
  flags.setStyle(cc::PaintFlags::kFill_Style);
  flags.setColor(GetColorProvider()->GetColor(kColorToolbar));
  if (loading_) {
    canvas->DrawRect(gfx::RectF(GetLocalBounds()), flags);
    const SkColor foreground = GetColorProvider()->GetColor(kColorToolbarText);
    const gfx::FontList font;
    flags.setColor(SkColorSetRGB(55, 125, 237));
    canvas->DrawCircle(gfx::PointF(23, 28), 5, flags);
    canvas->DrawStringRect(u"蓝豆助手", font.DeriveWithSizeDelta(2), foreground,
                           gfx::Rect(38, 14, std::max(0, width() - 44), 28));
    const auto* status = load_failed_ ? u"DSH 连接失败"
                        : slow_load_ ? u"正在等待 DSH 响应…"
                                     : u"正在启动 DSH…";
    canvas->DrawStringRect(status, font, foreground,
                           gfx::Rect(18, 49, std::max(0, width() - 24), 23));
    canvas->DrawStringRect(u"您可以继续浏览网页", font, foreground,
                           gfx::Rect(18, 72, std::max(0, width() - 24), 22));
    return;
  }
  if (docked_right_ && FullViewportVisible()) {
    // Keep the middle transparent. The DSH stylesheet supplies the card
    // surfaces and shadow inside these two native regions.
    canvas->DrawRect(gfx::RectF(DockedSidebarBounds()), flags);
    canvas->DrawRect(gfx::RectF(DockedConversationBounds()), flags);
    canvas->DrawRect(gfx::RectF(DockedFilePreviewBounds()), flags);
    return;
  }
  SkPathBuilder builder;
  builder.addRRect(gfx::RoundedRectToSkRRect(
      VisibleCardBounds(),
      !FullViewportVisible() ? gfx::RoundedCornersF()
                 : gfx::RoundedCornersF(0, kCornerRadius, kCornerRadius, 0)));
  canvas->DrawPath(builder.detach(), flags);
}

bool EnvOverlayHost::AllowsNativeEvent(gfx::NativeView child,
                                      const gfx::Point& root_point) const {
  // Native child surfaces otherwise consume input before the overlaid Views
  // sibling is considered. Only reserve the visible preview's hit rectangle.
  if (preview_view_ && preview_view_->ContainsRootPoint(root_point)) {
    return false;
  }
  if (!IsLayerShown() || !web_view_->holder() || !GetWidget()) {
    return true;
  }
  aura::Window* container = web_view_->holder()->GetNativeViewContainer();
  if (!container || !(child == container || container->Contains(child))) {
    return true;
  }
  if (loading_) {
    return false;
  }
  gfx::Point point(root_point);
  views::View::ConvertPointToTarget(GetWidget()->GetRootView(), this, &point);
  return IsInteractivePoint(point);
}

void EnvOverlayHost::OnDidAddMessageToConsole(
    content::RenderFrameHost* source_frame,
    blink::mojom::ConsoleMessageLevel log_level,
    const std::u16string& message,
    int32_t line_no,
    const std::u16string& source_id,
    const std::optional<std::u16string>& untrusted_stack_trace) {
  // One-way UI notifications from this embedded workbench only. No file-channel
  // race, repeated HTTP poll, navigation, or script execution in the renderer.
  if (awaiting_commit_ || load_failed_ || !browser_view_ || !web_contents() ||
      source_frame != web_contents()->GetPrimaryMainFrame() ||
      source_frame->GetLastCommittedOrigin() != url::Origin::Create(url_)) {
    return;
  }
  const std::string text = base::UTF16ToUTF8(message);
  constexpr char prefix[] = "LAN_OVERLAY_UI:";
  if (!text.starts_with(prefix) || text.size() > 1024) {
    return;
  }
  auto parsed = base::JSONReader::Read(text.substr(sizeof(prefix) - 1),
                                       base::JSON_PARSE_RFC);
  if (!parsed || !parsed->is_dict()) {
    return;
  }
  const auto& value = parsed->GetDict();
  const std::string* action = value.FindString("action");
  if (action && (*action == "theme-connect" || *action == "theme" ||
                 *action == "theme-detach")) {
    if (!IsWorkbenchLaunch(url_)) {
      return;
    }
    if (*action == "theme-connect") {
      // Blink can group a same-process child's console with its local root.
      // Deliver the per-document channel only to the committed main frame,
      // scoped to the workbench origin. A log line alone cannot set a mode.
      if (theme_channel_.empty()) {
        theme_channel_ = base::UnguessableToken::Create().ToString();
      }
      const auto origin = url::Origin::Create(url_);
      content::MessagePortProvider::PostMessageToFrame(
          source_frame->GetPage(), /*source_origin=*/nullptr, &origin,
          u"LAN_BROWSER_THEME:" + base::UTF8ToUTF16(theme_channel_));
      return;
    }
    const std::string* channel = value.FindString("channel");
    if (!channel || theme_channel_.empty() || *channel != theme_channel_) {
      return;
    }
    if (*action == "theme-detach") {
      StopThemeSync();
      return;
    }
    const auto* mode = value.FindString("preference");
    using Scheme = ThemeService::BrowserColorScheme;
    if (mode && *mode == "system") {
      FollowWorkbenchTheme(Scheme::kSystem);
    } else if (mode && *mode == "light") {
      FollowWorkbenchTheme(Scheme::kLight);
    } else if (mode && *mode == "dark") {
      FollowWorkbenchTheme(Scheme::kDark);
    }
    return;
  }
  if (action && (*action == "workspace-center" ||
                 *action == "workspace-enlarge")) {
    web_view_->PositionWorkspace(*action == "workspace-enlarge");
    return;
  }
  if (action && *action == "dock-regions") {
    const int width = value.FindInt("viewport_width").value_or(0);
    const int height = value.FindInt("viewport_height").value_or(0);
    DockRegions regions;
    if (width > 0 && height > 0) {
      regions.viewport = gfx::Size(width, height);
      const auto read_rect = [&value, width, height](const char* key) {
        const auto* list = value.FindList(key);
        if (!list || list->size() != 4) {
          return gfx::Rect();
        }
        const int x = (*list)[0].GetIfInt().value_or(-1);
        const int y = (*list)[1].GetIfInt().value_or(-1);
        const int right = (*list)[2].GetIfInt().value_or(-1);
        const int bottom = (*list)[3].GetIfInt().value_or(-1);
        if (x < 0 || y < 0 || right <= x || bottom <= y ||
            right > width || bottom > height) {
          return gfx::Rect();
        }
        return gfx::Rect(x, y, right - x, bottom - y);
      };
      regions.conversation = read_rect("conversation");
      regions.preview = read_rect("preview");
    }
    base::SingleThreadTaskRunner::GetCurrentDefault()->PostTask(
        FROM_HERE, base::BindOnce(&EnvOverlayHost::ApplyDockRegions,
                                  document_weak_factory_.GetWeakPtr(),
                                  regions));
    return;
  }
  if (!action || (*action != "ready" && *action != "collapse" &&
                  *action != "expand" && *action != "dock" &&
                  *action != "undock" && *action != "dock-mode" &&
                  *action != "dock-resize" && *action != "dock-resize-start" &&
                  *action != "dock-resize-end")) {
    return;
  }
  const int sidebar_width = value.FindInt("sidebar_width").value_or(0);
  const int conversation_width =
      value.FindInt("conversation_width").value_or(0);
  const bool fixed_right = value.FindBool("fixed_right").value_or(false);
  const bool docked_left = value.FindBool("docked_left").value_or(false);
  base::SingleThreadTaskRunner::GetCurrentDefault()->PostTask(
      FROM_HERE, base::BindOnce(&EnvOverlayHost::ApplyPageAction,
                               document_weak_factory_.GetWeakPtr(), *action,
                               sidebar_width, conversation_width,
                               fixed_right, docked_left,
                               value.FindBool("shell_ready").value_or(false),
                               value.FindBool("modal_visible")));
}

void EnvOverlayHost::FollowWorkbenchTheme(
    ThemeService::BrowserColorScheme scheme) {
  auto* profile =
      Profile::FromBrowserContext(web_contents()->GetBrowserContext());
  if (!profile || profile->IsOffTheRecord() || profile->ShutdownStarted()) {
    return;
  }
  // Windows sharing a profile share its color scheme. Keep other attached
  // workbenches from restoring a stale value during a settings change.
  PrefService* settings = profile->GetPrefs();
  for (const auto& [view, host] : Hosts()) {
    if (host->theme_prefs_.prefs() == settings) {
      host->workbench_scheme_ = scheme;
    }
  }
  workbench_scheme_ = scheme;
  if (theme_prefs_.IsEmpty()) {
    theme_prefs_.Init(settings);
    theme_prefs_.Add(prefs::kBrowserColorScheme,
                     base::BindRepeating(&EnvOverlayHost::QueueThemeSync,
                                         document_weak_factory_.GetWeakPtr()));
  }
  QueueThemeSync();
}

void EnvOverlayHost::QueueThemeSync() {
  if (!workbench_scheme_ || theme_sync_queued_ || !theme_prefs_.prefs() ||
      theme_prefs_.prefs()->GetInteger(prefs::kBrowserColorScheme) ==
          static_cast<int>(*workbench_scheme_)) {
    return;
  }
  // Avoid re-entering renderer IPC or Chromium's own preference notification.
  base::SingleThreadTaskRunner::GetCurrentDefault()->PostTask(
      FROM_HERE, base::BindOnce(&EnvOverlayHost::ApplyWorkbenchTheme,
                                document_weak_factory_.GetWeakPtr()));
  theme_sync_queued_ = true;
}

void EnvOverlayHost::ApplyWorkbenchTheme() {
  theme_sync_queued_ = false;
  if (!workbench_scheme_ || awaiting_commit_ || load_failed_ ||
      !browser_view_ || !web_contents() || web_contents()->IsBeingDestroyed() ||
      !theme_prefs_.prefs() ||
      theme_prefs_.prefs()->IsManagedPreference(prefs::kBrowserColorScheme)) {
    return;
  }
  Profile* profile = browser_view_->GetProfile();
  if (!profile || profile->ShutdownStarted() ||
      profile->GetPrefs() != theme_prefs_.prefs()) {
    return;
  }
  auto* service = ThemeServiceFactory::GetForProfileIfExists(profile);
  if (service && !service->UsingPolicyTheme() &&
      service->GetBrowserColorScheme() != *workbench_scheme_) {
    service->SetBrowserColorScheme(*workbench_scheme_);
  }
}

void EnvOverlayHost::StopThemeSync() {
  theme_prefs_.Reset();
  workbench_scheme_.reset();
}

void EnvOverlayHost::ApplyDockRegions(DockRegions regions) {
  if (regions == dock_regions_) {
    return;
  }
  const int old_width = DockedConversationBounds().width() +
                        DockedFilePreviewBounds().width();
  dock_regions_ = regions;
  const int new_width = DockedConversationBounds().width() +
                        DockedFilePreviewBounds().width();
  if (fixed_right_ && browser_view_ && old_width != new_width) {
    browser_view_->InvalidateLayout();
  }
  SchedulePaint();
}

void EnvOverlayHost::ApplyPageAction(std::string action, int sidebar_width,
                                     int conversation_width, bool fixed_right,
                                     bool docked_left,
                                     bool shell_ready,
                                     std::optional<bool> modal_visible) {
  if (!browser_view_) {
    return;
  }
  if (action == "dock-resize" || action == "dock-resize-start" ||
      action == "dock-resize-end") {
    if (action == "dock-resize-end") {
      resizing_conversation_ = false;
    }
    if (docked_right_ && FullViewportVisible()) {
      if (action == "dock-resize-start") {
        resizing_conversation_ = true;
      }
      SetConversationWidth(conversation_width);
    }
    return;
  }
  if (shell_ready) {
    bootstrap_visible_ = false;
  }
  // Layout-only messages do not carry modal state. A dock update arriving
  // after the login dialog mounts must not clip it or reopen a hidden host.
  if (modal_visible.has_value()) {
    modal_visible_ = *modal_visible;
  }
  // DSH's own collapsed sidebar is 56 DIP; both sidebar states reserve space.
  if (sidebar_width >= 32 && sidebar_width <= 480 &&
      sidebar_width_ != sidebar_width) {
    sidebar_width_ = sidebar_width;
    browser_view_->InvalidateLayout();
  }
  if (shell_ready || modal_visible_) {
    RevealPage();
  }
  if (action == "collapse") {
    CollapseToRail();
  } else if (action == "expand") {
    ExpandFromRail();
  } else if (action == "dock" || action == "dock-mode") {
    SetDocked(true, conversation_width, fixed_right, docked_left);
  } else if (action == "undock") {
    SetDocked(false, conversation_width, false);
  } else {
    LayoutContents();
    SchedulePaint();
  }
}

void EnvOverlayHost::SetOverlayVisible(bool visible) {
  const bool changed = GetVisible() != visible ||
                       (web_view_ && web_view_->GetVisible() != visible);
  SetVisible(visible);
  if (web_view_) {
    web_view_->SetVisible(visible);
  }
  // The page reads its state from this file; without the write on hide/show it kept seeing the old value and retried forever.
  WriteLayerStateFile();
  if (changed && browser_view_) {
    browser_view_->InvalidateLayout();
  }
  LOG(ERROR) << "ENVOVERLAY: visible=" << visible << " " << Describe();
}

void EnvOverlayHost::SetShrunk(bool shrunk) {
  const bool changed = shrunk_ != shrunk;
  shrunk_ = shrunk;
  LayoutContents();
  SetVisible(true);
  if (web_view_) {
    web_view_->SetVisible(true);
  }
  if (changed && browser_view_) {
    browser_view_->InvalidateLayout();
  }
}

void EnvOverlayHost::WriteLayerStateFile() {
  Profile* profile = browser_view_ ? browser_view_->GetProfile() : nullptr;
  if (!profile) {
    return;
  }
  const std::string json = std::string("{\"collapsed\": ") +
                           (collapsed_ ? "true" : "false") +
                           ", \"visible\": " +
                           (IsLayerShown() ? "true" : "false") +
                           ", \"docked_right\": " +
                           (docked_right_ ? "true" : "false") +
                           ", \"fixed_right\": " +
                           (fixed_right_ ? "true" : "false") +
                           ", \"conversation_width\": " +
                           base::NumberToString(conversation_width_) + "}";
  base::FilePath path = profile->GetPath().AppendASCII("lan-layer-state.json");
  base::WriteFile(path, json);
}

void EnvOverlayHost::CollapseToRail() {
  resizing_conversation_ = false;
  if (loading_) {
    collapsed_ = true;
    return;
  }
  if (bootstrap_visible_ || modal_visible_) {
    // A modal must remain fully visible when shown, but may not trap the
    // browser. Hide the whole host without cancelling/reloading its dialog.
    SetOverlayVisible(false);
    return;
  }
  collapsed_ = true;
  LayoutContents();               // the clip changes here, in the same frame as the click
  SchedulePaint();
  SetOverlayVisible(true);                // stays on screen: the sidebar must stay visible
  LOG(ERROR) << "ENVOVERLAY: conversation collapsed, " << Describe();
}

void EnvOverlayHost::ExpandFromRail() {
  collapsed_ = false;
  LayoutContents();
  SchedulePaint();
  SetOverlayVisible(true);
  LOG(ERROR) << "ENVOVERLAY: conversation expanded, " << Describe();
}

bool EnvOverlayHost::PressLandedOnLayer(const ui::MouseEvent& event) const {
  if (preview_view_ && preview_view_->ContainsRootPoint(event.root_location())) {
    return true;
  }
  if (GetWidget()) {
    // A WebContents modal can report the browser frame as the event target
    // instead of its child native window. Geometry is the reliable source for
    // checkbox and approval-dialog hit testing in that case.
    gfx::Point point(event.root_location());
    // MouseEvent::root_location() is relative to the browser root widget,
    // while IsInteractivePoint() expects coordinates in this host view.
    // Convert through the root view instead of treating the root point as a
    // screen point. This remains correct when the browser window moves or the
    // display scale changes.
    views::View::ConvertPointToTarget(GetWidget()->GetRootView(), this,
                                      &point);
    if (IsInteractivePoint(point)) {
      return true;
    }
  }
  aura::Window* target = static_cast<aura::Window*>(event.target());
  aura::Window* layer_window =
      (web_view_ && web_view_->holder()) ? web_view_->holder()->native_view() : nullptr;
  if (!target || !layer_window ||
      !(target == layer_window || layer_window->Contains(target))) {
    return false;
  }
  if (docked_right_ && FullViewportVisible() && GetWidget()) {
    gfx::Point point(event.root_location());
    views::View::ConvertPointToTarget(GetWidget()->GetRootView(), this,
                                      &point);
    // The native WebContents spans the whole window in dock mode. Treat the
    // transparent middle as page input even when the pre-target event still
    // reports the overlay's native window as its target.
    return IsInteractivePoint(point);
  }
  // Once the native target is inside the overlay, preserve the event for the
  // embedded DSH page. This includes permission dialogs whose child frame is
  // not exposed as the original target window.
  return true;
}

bool EnvOverlayHost::PressLandedOnPage(const ui::MouseEvent& event) const {
  aura::Window* target = static_cast<aura::Window*>(event.target());
  if (!target) {
    return false;
  }
  // Chrome presses target the frame window: a different pointer from the widget window but the same screen
  // rect (measured: both 331,106 1386x894), so geometry identifies it.
  if (event_window_ && target->GetBoundsInScreen() == event_window_->GetBoundsInScreen()) {
    return false;
  }
  // Environment activation can replace the tab and its native view.
  const_cast<EnvOverlayHost*>(this)->RefreshPageWindow();
  return page_window_ && (target == page_window_ || page_window_->Contains(target));
}

std::string EnvOverlayHost::Describe() const {
  std::string text = "host=" + bounds().ToString() +
                     " visible=" + base::NumberToString(GetVisible() ? 1 : 0) +
                     " layer=" + base::NumberToString(IsLayerShown() ? 1 : 0) +
                     " collapsed=" + base::NumberToString(collapsed_ ? 1 : 0) +
                     " loading=" + base::NumberToString(loading_ ? 1 : 0) +
                     " load_failed=" + base::NumberToString(load_failed_ ? 1 : 0) +
                     " slow_load=" + base::NumberToString(slow_load_ ? 1 : 0) +
                     " bootstrap=" + base::NumberToString(bootstrap_visible_ ? 1 : 0) +
                     " modal=" + base::NumberToString(modal_visible_ ? 1 : 0);
  text += " docked_right=" + base::NumberToString(docked_right_ ? 1 : 0) +
          " fixed_right=" + base::NumberToString(fixed_right_ ? 1 : 0) +
          " conversation_width=" + base::NumberToString(conversation_width_);
  if (web_view_) {
    text += web_view_->WorkspaceGeometry();
    text += " webview=" + web_view_->bounds().ToString();
    text += " card=" + VisibleCardBounds().ToString();
    text += " native_clip=" + web_view_->holder()->GetNativeViewClipRect().ToString();
  }
  text += " reserved=" + base::NumberToString(reserved_width_);
  if (content_area_) {
    text += " page=" + content_area_->bounds().ToString();
  }
  text += " area=" + full_content_bounds_.ToString();
  if (preview_view_) {
    text += preview_view_->Describe();
  }
  return text;
}

void EnvOverlayHost::InstallClickAway(aura::Window* event_window) {
  if (!event_window) {
    return;
  }
  event_window_ = event_window;
  click_away_ = std::make_unique<EnvOverlayClickAway>(this);
  event_window_->AddPreTargetHandler(click_away_.get());
  LOG(ERROR) << "ENVOVERLAY: click-away installed on "
             << event_window_->GetBoundsInScreen().ToString();
}

namespace {

EnvOverlayHost* Find(BrowserWindowInterface* window) {
  BrowserView* browser_view = BrowserView::GetBrowserViewForBrowser(window);
  if (!browser_view) {
    return nullptr;
  }
  auto it = Hosts().find(browser_view);
  return it == Hosts().end() ? nullptr : it->second;
}

// Reads the workbench state file: `LAN_PRODUCT_HOME` first (exported by the launcher), then up to six ancestors
// of the executable directory.
GURL WorkbenchUrlFromStateFile() {
  std::vector<base::FilePath> candidates;
  if (std::optional<std::string> home =
          base::Environment::Create()->GetVar("LAN_PRODUCT_HOME")) {
    candidates.push_back(base::FilePath::FromUTF8Unsafe(*home).AppendASCII(".dsh-web.json"));
  }
  base::FilePath exe_dir;
  if (base::PathService::Get(base::DIR_EXE, &exe_dir)) {
    base::FilePath dir = exe_dir;
    for (int depth = 0; depth < 6 && !dir.empty(); ++depth) {
      candidates.push_back(dir.AppendASCII(".dsh-web.json"));
      dir = dir.DirName();
    }
  }
  for (const base::FilePath& state : candidates) {
    std::string contents;
    if (!base::ReadFileToString(state, &contents)) {
      continue;
    }
    std::optional<base::Value> parsed = base::JSONReader::Read(contents, base::JSON_PARSE_RFC);
    if (!parsed || !parsed->is_dict()) {
      continue;
    }
    if (const std::string* url = parsed->GetDict().FindString("url")) {
      LOG(ERROR) << "ENVOVERLAY: workbench url from " << state.value();
      return GURL(*url);
    }
  }
  return GURL();
}

}  // namespace

GURL WorkbenchUrlForProduct() {
  return WorkbenchUrlFromStateFile();
}

bool OverlayAllowsNativeEvent(BrowserView* browser_view,
                              gfx::NativeView child,
                              const gfx::Point& root_point) {
  auto it = Hosts().find(browser_view);
  return it == Hosts().end() || it->second->AllowsNativeEvent(child, root_point);
}

gfx::Rect ReserveAssistantSidebar(views::View* browser_view,
                                  const gfx::Rect& content_bounds) {
  for (const auto& [view, host] : Hosts()) {
    if (view == browser_view) {
      return host->ReserveContentBounds(content_bounds);
    }
  }
  return content_bounds;
}

bool ShowOverlay(BrowserWindowInterface* window, const GURL& url, std::string* error) {
  BrowserView* browser_view = BrowserView::GetBrowserViewForBrowser(window);
  if (!browser_view) {
    *error = "no browser view";
    return false;
  }
  if (EnvOverlayHost* existing = Find(window)) {
    existing->NavigateTo(url);
    if (existing->IsShrunk()) {
      existing->SetShrunk(false);
    }
    existing->SetOverlayVisible(true);
    LOG(ERROR) << "ENVOVERLAY: reused existing host " << existing->Describe();
    return true;
  }
  views::View* content_area = browser_view->contents_container();
  auto host = std::make_unique<EnvOverlayHost>(browser_view->GetProfile(), url, browser_view,
                                               content_area);
  EnvOverlayHost* raw = browser_view->AddChildView(std::move(host));
  Hosts()[browser_view] = raw;

  if (views::Widget* widget = browser_view->GetWidget()) {
    raw->InstallClickAway(widget->GetNativeWindow());
  }
  if (views::WebView* contents_view = browser_view->GetActiveContentsWebView()) {
    if (contents_view->holder()) {
      raw->SetPageWindow(contents_view->holder()->native_view());
    }
  }
  raw->SetOverlayVisible(true);
  return true;
}

bool HideOverlay(BrowserWindowInterface* window) {
  if (EnvOverlayHost* host = Find(window)) {
    host->SetOverlayVisible(false);
    return true;
  }
  return false;
}

bool SetOverlayWidth(BrowserWindowInterface* window, int width) {
  if (EnvOverlayHost* host = Find(window)) {
    host->SetWidthOverride(width);
    LOG(ERROR) << "ENVOVERLAY: width override " << width << " " << host->Describe();
    return true;
  }
  return false;
}

bool CollapseOverlayToRail(BrowserWindowInterface* window) {
  if (EnvOverlayHost* host = Find(window)) {
    host->CollapseToRail();
    return true;
  }
  return false;
}

bool ExpandOverlayFromRail(BrowserWindowInterface* window) {
  if (EnvOverlayHost* host = Find(window)) {
    host->ExpandFromRail();
    return true;
  }
  return false;
}

bool DockOverlayToRight(BrowserWindowInterface* window, int conversation_width,
                        bool fixed_right) {
  if (EnvOverlayHost* host = Find(window)) {
    host->SetDocked(true, conversation_width, fixed_right);
    return true;
  }
  return false;
}

bool UndockOverlayFromRight(BrowserWindowInterface* window) {
  if (EnvOverlayHost* host = Find(window)) {
    host->SetDocked(false, 0, false);
    return true;
  }
  return false;
}

bool ShrinkOverlay(BrowserWindowInterface* window) {
  if (EnvOverlayHost* host = Find(window)) {
    host->SetShrunk(true);
    return true;
  }
  return false;
}

bool RestoreOverlay(BrowserWindowInterface* window) {
  if (EnvOverlayHost* host = Find(window)) {
    host->SetShrunk(false);
    host->SetOverlayVisible(true);
    return true;
  }
  return false;
}

bool RefreshOverlay(BrowserWindowInterface* window, const GURL& url) {
  if (EnvOverlayHost* host = Find(window)) {
    host->NavigateTo(url);
    return true;
  }
  return false;
}

bool OverlayVisible(BrowserWindowInterface* window) {
  EnvOverlayHost* host = Find(window);
  return host && host->IsLayerShown();
}

std::string OverlayGeometry(BrowserWindowInterface* window) {
  EnvOverlayHost* host = Find(window);
  return host ? host->Describe() : "none";
}

int UpdateAutomationCursor(Profile* profile, const std::string& env_id,
                           float x, float y, const std::string& action) {
  if (!profile) {
    return 0;
  }
  for (const auto& [browser_view, host] : Hosts()) {
    if (browser_view && browser_view->GetProfile() == profile && host) {
      const int duration_ms = host->SetAutomationCursor(env_id, x, y, action);
      LOG(ERROR) << "ENVCURSOR: env=" << env_id << " action=" << action
                 << " x=" << x << " y=" << y;
      return duration_ms;
    }
  }
  return 0;
}

bool HideAutomationCursor(Profile* profile) {
  if (!profile) {
    return false;
  }
  bool hidden = false;
  for (const auto& [browser_view, host] : Hosts()) {
    if (browser_view && browser_view->GetProfile() == profile && host) {
      host->HideAutomationCursor();
      hidden = true;
    }
  }
  return hidden;
}

void ShowAssistantLayer(BrowserWindowInterface* window) {
  if (!window || OverlayVisible(window)) {
    return;
  }
  ToggleAssistantLayer(window);
}

void ToggleAssistantLayer(BrowserWindowInterface* window) {
  if (!window) {
    return;
  }
  LOG(ERROR) << "ENVOVERLAY: toggle: host=" << (Find(window) ? "found" : "null")
             << " visible=" << OverlayVisible(window);
  if (OverlayVisible(window)) {
    HideOverlay(window);
    return;
  }
  // The live host already owns its URL and native clip. Restoring it must not
  // depend on a service state file, which may be changing during recovery.
  if (Find(window)) {
    RestoreOverlay(window);
    return;
  }
  if (const GURL url = WorkbenchUrlFromStateFile(); url.is_valid()) {
    std::string error;
    ShowOverlay(window, url, &error);
    return;
  }
  LOG(ERROR) << "ENVOVERLAY: toggle ignored, no workbench url";
}

BEGIN_METADATA(EnvOverlayHost)
END_METADATA

}  // namespace env
