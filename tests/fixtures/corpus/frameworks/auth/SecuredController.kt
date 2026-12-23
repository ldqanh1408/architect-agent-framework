import org.springframework.security.access.prepost.PreAuthorize
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.RequestMapping

@RequestMapping("/kt-admin")
@PreAuthorize("hasRole('ADMIN')")
class SecuredController {
    @GetMapping("/stats")
    fun stats(): String = "stats"
}

@RequestMapping("/kt-items")
class ItemKtController {
    @PreAuthorize("isAuthenticated()")
    @GetMapping("/mine")
    fun mine(): String = "mine"

    @GetMapping("/public")
    fun open(): String = "open"
}
