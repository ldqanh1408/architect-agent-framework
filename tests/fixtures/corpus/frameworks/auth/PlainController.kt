import org.springframework.security.access.prepost.PreAuthorize
import org.springframework.web.bind.annotation.GetMapping

class PlainController {
    @GetMapping("/plain-kt")
    fun plain(): String = "plain"
}
