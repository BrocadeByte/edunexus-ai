package io.github.brocadebyte.edunexus.user.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.api.dto.user.LoginFormDTO;
import io.github.brocadebyte.edunexus.api.dto.user.UserDTO;
import io.github.brocadebyte.edunexus.common.domain.dto.LoginUserDTO;
import io.github.brocadebyte.edunexus.user.domain.dto.UserFormDTO;
import io.github.brocadebyte.edunexus.user.domain.po.User;
import io.github.brocadebyte.edunexus.user.domain.vo.UserDetailVO;

/**
 * <p>
 * 学员用户表 服务类
 * </p>
 *
 * @author 虎哥
 * @since 2022-06-28
 */
public interface IUserService extends IService<User> {
    LoginUserDTO queryUserDetail(LoginFormDTO loginDTO, boolean isStaff);

    void resetPassword(Long userId);

    UserDetailVO myInfo();

    void addUserByPhone(User user, String code);

    void updatePasswordByPhone(String cellPhone, String code, String password);

    Long saveUser(UserDTO userDTO);

    void updateUser(UserDTO userDTO);

    void updateUserWithPassword(UserFormDTO userDTO);
}
