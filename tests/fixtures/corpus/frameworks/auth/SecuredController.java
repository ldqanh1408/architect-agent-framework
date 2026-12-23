import jakarta.annotation.security.RolesAllowed;
import org.springframework.security.access.annotation.Secured;
import org.springframework.security.access.prepost.PostAuthorize;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;

@RequestMapping("/admin")
@PreAuthorize("hasRole('ADMIN')")
public class SecuredController {
    @GetMapping("/users")
    public String users() {
        return "users";
    }
}

@RequestMapping("/items")
class ItemController {
    @Secured("ROLE_EDITOR")
    @PostMapping
    public String create() {
        return "created";
    }

    @RolesAllowed("AUDITOR")
    @GetMapping("/audit")
    public String audit() {
        return "audit";
    }

    @PostAuthorize("returnObject != null")
    @GetMapping("/detail")
    public String detail() {
        return "detail";
    }

    @GetMapping("/public")
    public String open() {
        return "open";
    }
}
