from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from . import services


@require_GET
def index(request):
    return render(request, "converter/index.html")


@require_POST
def start(request):
    url = request.POST.get("url", "").strip()
    try:
        bitrate = int(request.POST.get("bitrate", 192))
    except ValueError:
        bitrate = 192
    if bitrate not in (128, 192, 256, 320):
        bitrate = 192
    playlist = request.POST.get("playlist") == "on"
    minus_one = request.POST.get("minus_one") == "on"
    method = request.POST.get("method", "fast")
    if method not in ("fast", "ai"):
        method = "fast"
    custom_name = services.safe_name(request.POST.get("filename", ""))
    try:
        clip = int(request.POST.get("clip", 0))
    except ValueError:
        clip = 0
    if clip not in (0, 20, 30):
        clip = 0
    try:
        start = max(0, min(int(request.POST.get("start") or 0), 36000))
    except ValueError:
        start = 0

    if not services.is_valid_url(url):
        return JsonResponse({"error": "Please enter a valid YouTube link."}, status=400)
    if minus_one and method == "ai" and not services.demucs_available():
        return JsonResponse(
            {"error": "AI mode needs Demucs installed (see README). Use Fast mode instead."}, status=400
        )
    return JsonResponse({"job_id": services.start_job(url, bitrate, playlist, minus_one, method, custom_name, clip, start)})


@require_GET
def status(request, job_id):
    job = services.get_job(job_id)
    if job is None:
        raise Http404
    return JsonResponse({k: job[k] for k in ("state", "stage", "percent", "title", "error", "filename")})


@require_GET
def download(request, job_id):
    job = services.get_job(job_id)
    if job is None or job["state"] != "done":
        raise Http404
    return FileResponse(open(job["path"], "rb"), as_attachment=True, filename=job["filename"])
