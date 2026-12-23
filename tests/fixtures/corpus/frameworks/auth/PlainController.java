import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.web.bind.annotation.GetMapping;

public class PlainController {
    @GetMapping("/plain")
    public String plain() {
        return "plain";
    }
}
